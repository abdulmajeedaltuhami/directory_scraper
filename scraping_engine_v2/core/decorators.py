"""
زخارف الأمان والتتبع لمحرك الكشط.

توفر هذه الوحدة زخارف (decorators) للتعامل الآمن مع الاستثناءات
وتتبع العمليات عبر النظام.
"""

import asyncio
import functools
import time
from typing import Any, Callable, Optional, TypeVar, Union
from loguru import logger
from .event_bus import EventBus, Event, EventType
from .exceptions import ScrapingBaseException

# أنواع الدوال
T = TypeVar('T')
AsyncFunc = Callable[..., Any]
SyncFunc = Callable[..., Any]


def safe_execution(
    fallback: Optional[Any] = None,
    reraise: bool = False,
    error_event: EventType = EventType.ERROR_OCCURRED
):
    """
    زخرفة للتعامل الآمن مع الاستثناءات في الدوال غير المتزامنة.
    
    يلتقط هذا الزخرف جميع الاستثناءات، يسجلها، ويبعث حدث خطأ إلى EventBus.
    
    Args:
        fallback: قيمة الإرجاع عند حدوث خطأ.
        reraise: ما إذا كان يجب إعادة رمي الاستثناء بعد المعالجة.
        error_event: نوع الحدث المراد إرساله عند الخطأ.
    
    Returns:
        دالة مزخرفة تتعامل مع الاستثناءات بأمان.
    
    Example:
        ```python
        @safe_execution(fallback=None)
        async def fetch_data(url: str) -> dict:
            return await httpx.get(url)
        ```
    """
    def decorator(func: AsyncFunc) -> AsyncFunc:
        @functools.wraps(func)
        async def wrapper(*args: Any, **kwargs: Any) -> Any:
            try:
                return await func(*args, **kwargs)
            except ScrapingBaseException as e:
                # تسجيل استثناءات الكشط المعروفة
                logger.error(
                    f"خطأ في {func.__name__}: {e.message}",
                    extra=e.to_dict()
                )
                
                # إرسال حدث الخطأ
                event_bus = await EventBus.get_instance()
                await event_bus.publish(Event(
                    event_type=error_event,
                    payload={
                        "function": func.__name__,
                        "error_type": e.__class__.__name__,
                        "message": e.message,
                        "details": e.details,
                        "recoverable": e.recoverable
                    },
                    source=func.__module__
                ))
                
                if reraise:
                    raise
                return fallback
            except Exception as e:
                # تسجيل الاستثناءات العامة
                logger.exception(
                    f"خطأ غير متوقع في {func.__name__}: {str(e)}",
                    extra={
                        "function": func.__name__,
                        "error_type": e.__class__.__name__,
                        "args": args[:3],
                        "kwargs_keys": list(kwargs.keys())
                    }
                )
                
                # إرسال حدث الخطأ
                event_bus = await EventBus.get_instance()
                await event_bus.publish(Event(
                    event_type=error_event,
                    payload={
                        "function": func.__name__,
                        "error_type": e.__class__.__name__,
                        "message": str(e),
                        "recoverable": False
                    },
                    source=func.__module__
                ))
                
                if reraise:
                    raise
                return fallback
        
        return wrapper
    return decorator


def safe_sync_execution(
    fallback: Optional[Any] = None,
    reraise: bool = False
):
    """
    زخرفة للتعامل الآمن مع الاستثناءات في الدوال المتزامنة.
    
    Args:
        fallback: قيمة الإرجاع عند حدوث خطأ.
        reraise: ما إذا كان يجب إعادة رمي الاستثناء بعد المعالجة.
    
    Returns:
        دالة مزخرفة تتعامل مع الاستثناءات بأمان.
    """
    def decorator(func: SyncFunc) -> SyncFunc:
        @functools.wraps(func)
        def wrapper(*args: Any, **kwargs: Any) -> Any:
            try:
                return func(*args, **kwargs)
            except ScrapingBaseException as e:
                logger.error(
                    f"خطأ في {func.__name__}: {e.message}",
                    extra=e.to_dict()
                )
                if reraise:
                    raise
                return fallback
            except Exception as e:
                logger.exception(
                    f"خطأ غير متوقع في {func.__name__}: {str(e)}",
                    extra={
                        "function": func.__name__,
                        "error_type": e.__class__.__name__
                    }
                )
                if reraise:
                    raise
                return fallback
        
        return wrapper
    return decorator


def traceable(operation_name: Optional[str] = None):
    """
    زخرفة لتتبع وقت تنفيذ العمليات.
    
    يسجل وقت البدء والانتهاء والمدة الكلية للعملية.
    
    Args:
        operation_name: اسم العملية للتسجيل (يستخدم اسم الدالة افتراضياً).
    
    Returns:
        دالة مزخرفة مع التتبع.
    
    Example:
        ```python
        @traceable("fetch_page")
        async def fetch(url: str) -> Response:
            return await client.get(url)
        ```
    """
    def decorator(func: AsyncFunc) -> AsyncFunc:
        @functools.wraps(func)
        async def wrapper(*args: Any, **kwargs: Any) -> Any:
            name = operation_name or func.__name__
            start_time = time.perf_counter()
            
            logger.debug(f"بدء {name}")
            
            try:
                result = await func(*args, **kwargs)
                duration = time.perf_counter() - start_time
                logger.debug(f"اكتمل {name} في {duration:.3f} ثانية")
                return result
            except Exception as e:
                duration = time.perf_counter() - start_time
                logger.error(f"فشل {name} بعد {duration:.3f} ثانية: {e}")
                raise
        
        return wrapper
    return decorator


def retry_async(
    max_attempts: int = 3,
    delay: float = 1.0,
    backoff: float = 2.0,
    exceptions: tuple = (Exception,)
):
    """
    زخرفة لإعادة المحاولة مع تأخير أسي للدوال غير المتزامنة.
    
    Args:
        max_attempts: الحد الأقصى لعدد المحاولات.
        delay: التأخير الأولي بالثواني.
        backoff: مضاعف التأخير لكل محاولة.
        exceptions: الاستثناءات التي تستدعي إعادة المحاولة.
    
    Returns:
        دالة مزخرفة مع إعادة المحاولة.
    """
    def decorator(func: AsyncFunc) -> AsyncFunc:
        @functools.wraps(func)
        async def wrapper(*args: Any, **kwargs: Any) -> Any:
            last_exception = None
            current_delay = delay
            
            for attempt in range(1, max_attempts + 1):
                try:
                    return await func(*args, **kwargs)
                except exceptions as e:
                    last_exception = e
                    
                    if attempt == max_attempts:
                        logger.error(
                            f"فشل {func.__name__} بعد {max_attempts} محاولات"
                        )
                        raise
                    
                    logger.warning(
                        f"محاولة {attempt}/{max_attempts} فشلت لـ {func.__name__}: {e}. "
                        f"إعادة المحاولة خلال {current_delay:.2f} ثانية"
                    )
                    await asyncio.sleep(current_delay)
                    current_delay *= backoff
            
            raise last_exception
        
        return wrapper
    return decorator


def with_timeout(timeout: float):
    """
    زخرفة لإضافة مهلة زمنية للدوال غير المتزامنة.
    
    Args:
        timeout: المهلة بالثواني.
    
    Returns:
        دالة مزخرفة مع المهلة.
    
    Raises:
        asyncio.TimeoutError: إذا انتهت المهلة.
    """
    def decorator(func: AsyncFunc) -> AsyncFunc:
        @functools.wraps(func)
        async def wrapper(*args: Any, **kwargs: Any) -> Any:
            try:
                return await asyncio.wait_for(func(*args, **kwargs), timeout=timeout)
            except asyncio.TimeoutError:
                logger.error(f"انتهت مهلة {func.__name__} بعد {timeout} ثانية")
                raise
        
        return wrapper
    return decorator


def singleton(cls):
    """
    زخرفة لتنفيذ نمط Singleton للفئات.
    
    يضمن وجود نسخة واحدة فقط من الفئة.
    
    Args:
        cls: الفئة المراد تزيينها.
    
    Returns:
        دالة لإنشاء النسخة الوحيدة.
    """
    instances: dict[type, Any] = {}
    _lock = asyncio.Lock()
    
    @functools.wraps(cls)
    async def get_instance(*args: Any, **kwargs: Any) -> Any:
        async with _lock:
            if cls not in instances:
                instances[cls] = cls(*args, **kwargs)
            return instances[cls]
    
    return get_instance


def cached(ttl: int = 300):
    """
    زخرفة للتخزين المؤقت البسيط للدوال غير المتزامنة.
    
    Args:
        ttl: وقت الصلاحية بالثواني.
    
    Returns:
        دالة مزخرفة مع التخزين المؤقت.
    """
    cache: dict[str, tuple[Any, float]] = {}
    _lock = asyncio.Lock()
    
    def decorator(func: AsyncFunc) -> AsyncFunc:
        @functools.wraps(func)
        async def wrapper(*args: Any, **kwargs: Any) -> Any:
            key = f"{func.__name__}:{args}:{tuple(sorted(kwargs.items()))}"
            
            async with _lock:
                if key in cache:
                    value, timestamp = cache[key]
                    if time.time() - timestamp < ttl:
                        logger.trace(f"استرجاع {func.__name__} من الذاكرة المؤقتة")
                        return value
                    else:
                        del cache[key]
            
            result = await func(*args, **kwargs)
            
            async with _lock:
                cache[key] = (result, time.time())
            
            return result
        
        wrapper.cache_clear = lambda: cache.clear()
        wrapper.cache_info = lambda: len(cache)
        
        return wrapper
    return decorator
