"""
محرك إعادة المحاولة الذكي - Retry Engine

يُوفر آليات متقدمة لإعادة المحاولات مع Backoff أسي وJitter
بناءً على مكتبة tenacity مع تخصيص كامل للسلوك.
"""

import asyncio
import random
from typing import Any, Callable, Optional, TypeVar, Union
from functools import wraps

from tenacity import (
    AsyncRetrying,
    retry_if_exception_type,
    stop_after_attempt,
    wait_exponential_jitter,
    before_sleep_log,
    after_log,
    RetryError,
)
from loguru import logger

from core.event_bus import EventBus, EventType
from core.exceptions import NetworkError, AntiBotError, RateLimitError
from observability.logger import setup_logging

# إعداد التسجيل
setup_logging()

T = TypeVar('T')


class RetryConfig:
    """
    تكوين محرك إعادة المحاولة.
    
    Attributes:
        max_attempts: الحد الأقصى لعدد المحاولات
        base_delay: التأخير الأساسي بالثواني
        max_delay: الحد الأقصى للتأخير بالثواني
        jitter: نسبة التباين العشوائي (0-1)
        exponential_base: أساس الدالة الأسية
        retryable_exceptions: قائمة الاستثناءات القابلة لإعادة المحاولة
    """
    
    def __init__(
        self,
        max_attempts: int = 5,
        base_delay: float = 1.0,
        max_delay: float = 60.0,
        jitter: float = 0.3,
        exponential_base: float = 2.0,
        retryable_exceptions: Optional[tuple] = None,
    ):
        self.max_attempts = max_attempts
        self.base_delay = base_delay
        self.max_delay = max_delay
        self.jitter = jitter
        self.exponential_base = exponential_base
        self.retryable_exceptions = retryable_exceptions or (
            NetworkError,
            ConnectionError,
            TimeoutError,
            RateLimitError,
        )
    
    def get_wait_strategy(self):
        """
        الحصول على استراتيجية الانتظار مع Jitter.
        
        Returns:
            دالة انتظار من tenacity
        """
        return wait_exponential_jitter(
            initial=self.base_delay,
            max=self.max_delay,
            exp_base=self.exponential_base,
            jitter=self.jitter,
        )


class RetryEngine:
    """
    محرك إعادة المحاولة الرئيسي.
    
    يُدير عمليات إعادة المحاولة للمهام غير المتزامنة مع تتبع
    الإحصائيات وإرسال الأحداث إلى EventBus.
    
    Attributes:
        config: تكوين المحرك
        event_bus: ناشر الأحداث
        retry_counts: عداد المحاولات لكل عملية
    """
    
    def __init__(
        self,
        config: Optional[RetryConfig] = None,
        event_bus: Optional[EventBus] = None,
    ):
        self.config = config or RetryConfig()
        self.event_bus = event_bus or EventBus.get_instance()
        self._retry_counts: dict[str, int] = {}
        self._total_retries = 0
        self._successful_retries = 0
        self._failed_retries = 0
    
    async def execute_with_retry(
        self,
        func: Callable[..., T],
        *args: Any,
        operation_id: Optional[str] = None,
        **kwargs: Any,
    ) -> T:
        """
        تنفيذ دالة مع إعادة المحاولة التلقائية.
        
        Args:
            func: الدالة المراد تنفيذها
            *args: معاملات الموضع للدالة
            operation_id: معرف فريد للعملية للتتبع
            **kwargs: معاملات الكلمات المفتاحية للدالة
        
        Returns:
            نتيجة الدالة
        
        Raises:
            RetryError: عند فشل جميع المحاولات
        """
        if operation_id is None:
            operation_id = f"{func.__name__}_{id(func)}"
        
        self._retry_counts[operation_id] = 0
        
        retrying = AsyncRetrying(
            stop=stop_after_attempt(self.config.max_attempts),
            wait=self.config.get_wait_strategy(),
            retry=retry_if_exception_type(self.config.retryable_exceptions),
            before_sleep=before_sleep_log(logger, logger.level("INFO").no),
            reraise=True,
        )
        
        try:
            result = await retrying(func, *args, **kwargs)
            if self._retry_counts[operation_id] > 0:
                self._successful_retries += 1
                await self.event_bus.publish(
                    EventType.RETRY_SUCCESS,
                    {
                        "operation_id": operation_id,
                        "attempts": self._retry_counts[operation_id] + 1,
                    },
                )
            return result
        except RetryError as e:
            self._failed_retries += 1
            logger.error(f"فشل العملية {operation_id} بعد {self.config.max_attempts} محاولات")
            await self.event_bus.publish(
                EventType.RETRY_FAILED,
                {
                    "operation_id": operation_id,
                    "error": str(e),
                    "total_attempts": self.config.max_attempts,
                },
            )
            raise
        except Exception as e:
            # استثناء غير قابل لإعادة المحاولة
            logger.error(f"استثناء غير متوقع في {operation_id}: {e}")
            raise
    
    def with_retry_decorator(
        self,
        operation_id: Optional[str] = None,
    ) -> Callable[[Callable[..., T]], Callable[..., T]]:
        """
        مزين لإضافة سلوك إعادة المحاولة للدوال.
        
        Args:
            operation_id: معرف العملية
        
        Returns:
            المزين الجاهز للاستخدام
        """
        def decorator(func: Callable[..., T]) -> Callable[..., T]:
            @wraps(func)
            async def wrapper(*args: Any, **kwargs: Any) -> T:
                op_id = operation_id or f"{func.__name__}_{id(func)}"
                return await self.execute_with_retry(
                    func, *args, operation_id=op_id, **kwargs
                )
            return wrapper
        return decorator
    
    def get_stats(self) -> dict[str, Any]:
        """
        الحصول على إحصائيات المحرك.
        
        Returns:
            قاموس بالإحصائيات
        """
        return {
            "total_retries": self._total_retries,
            "successful_retries": self._successful_retries,
            "failed_retries": self._failed_retries,
            "success_rate": (
                self._successful_retries / max(1, self._successful_retries + self._failed_retries)
            ),
            "active_operations": len(self._retry_counts),
        }
    
    def reset_stats(self) -> None:
        """إعادة تعيين الإحصائيات."""
        self._retry_counts.clear()
        self._total_retries = 0
        self._successful_retries = 0
        self._failed_retries = 0


def safe_async_execute(
    max_attempts: int = 5,
    base_delay: float = 1.0,
    exceptions: Optional[tuple] = None,
) -> Callable[[Callable[..., T]], Callable[..., T]]:
    """
    مزين جاهز للتنفيذ الآمن مع إعادة المحاولة.
    
    Args:
        max_attempts: الحد الأقصى للمحاولات
        base_delay: التأخير الأساسي
        exceptions: الاستثناءات القابلة لإعادة المحاولة
    
    Returns:
        المزين الجاهز
    """
    config = RetryConfig(
        max_attempts=max_attempts,
        base_delay=base_delay,
        retryable_exceptions=exceptions,
    )
    engine = RetryEngine(config=config)
    return engine.with_retry_decorator()