"""
قاطع الدائرة - Circuit Breaker

يُطبق نمط Circuit Breaker لحماية النظام من الأعطال المتتالية
من خلال ثلاث حالات: Closed (مغلق)، Open (مفتوح)، Half-Open (نصف مفتوح).
"""

import asyncio
import time
from enum import Enum
from typing import Any, Callable, Optional, TypeVar
from dataclasses import dataclass, field
from functools import wraps

from loguru import logger

from core.event_bus import EventBus, EventType
from core.exceptions import CircuitBreakerError, NetworkError
from observability.logger import setup_logging

# إعداد التسجيل
setup_logging()

T = TypeVar('T')


class CircuitState(Enum):
    """حالات قاطع الدائرة."""
    
    CLOSED = "closed"  # الحالة الطبيعية، العمليات تعمل
    OPEN = "open"  # معطل مؤقتاً بسبب فشل متكرر
    HALF_OPEN = "half_open"  # اختبار لمعرفة إذا تعافى النظام


@dataclass
class CircuitStats:
    """إحصائيات قاطع الدائرة."""
    
    total_calls: int = 0
    successful_calls: int = 0
    failed_calls: int = 0
    rejected_calls: int = 0
    state_changes: int = 0
    last_failure_time: Optional[float] = None
    last_success_time: Optional[float] = None
    consecutive_failures: int = 0
    consecutive_successes: int = 0


class CircuitBreakerConfig:
    """
    تكوين قاطع الدائرة.
    
    Attributes:
        failure_threshold: عدد الفشل المتتالي لفتح القاطع
        success_threshold: عدد النجاح المتتالي لإغلاق القاطع (في Half-Open)
        timeout: الوقت بالثواني قبل الانتقال من Open إلى Half-Open
        half_open_max_calls: الحد الأقصى للمكالمات في حالة Half-Open
        excluded_exceptions: استثناءات لا تُحتسب كفشل
    """
    
    def __init__(
        self,
        failure_threshold: int = 5,
        success_threshold: int = 3,
        timeout: float = 30.0,
        half_open_max_calls: int = 3,
        excluded_exceptions: Optional[tuple] = None,
    ):
        self.failure_threshold = failure_threshold
        self.success_threshold = success_threshold
        self.timeout = timeout
        self.half_open_max_calls = half_open_max_calls
        self.excluded_exceptions = excluded_exceptions or (CircuitBreakerError,)


class CircuitBreaker:
    """
    قاطع الدائرة الرئيسي.
    
    يُراقب المكالمات الخارجية ويفتح الدائرة عند تكرار الفشل
    لمنع انهيار النظام.
    
    Attributes:
        name: اسم القاطع للتتبع
        config: التكوين
        event_bus: ناشر الأحداث
    """
    
    def __init__(
        self,
        name: str,
        config: Optional[CircuitBreakerConfig] = None,
        event_bus: Optional[EventBus] = None,
    ):
        self.name = name
        self.config = config or CircuitBreakerConfig()
        self.event_bus = event_bus or EventBus.get_instance()
        
        self._state = CircuitState.CLOSED
        self._stats = CircuitStats()
        self._last_state_change = time.time()
        self._half_open_calls = 0
        self._lock = asyncio.Lock()
    
    @property
    def state(self) -> CircuitState:
        """الحالة الحالية للقاطع."""
        return self._state
    
    @property
    def stats(self) -> CircuitStats:
        """الإحصائيات الحالية."""
        return self._stats
    
    async def _check_state_transition(self) -> None:
        """
        فحص الانتقال بين الحالات.
        
        يتحقق مما إذا كان يجب الانتقال من Open إلى Half-Open
        بناءً على انتهاء مهلة الانتظار.
        """
        if self._state == CircuitState.OPEN:
            elapsed = time.time() - self._last_state_change
            if elapsed >= self.config.timeout:
                await self._transition_to(CircuitState.HALF_OPEN)
    
    async def _transition_to(self, new_state: CircuitState) -> None:
        """
        الانتقال إلى حالة جديدة.
        
        Args:
            new_state: الحالة الجديدة
        """
        old_state = self._state
        self._state = new_state
        self._last_state_change = time.time()
        self._stats.state_changes += 1
        
        if new_state == CircuitState.HALF_OPEN:
            self._half_open_calls = 0
            self._stats.consecutive_failures = 0
        
        logger.info(
            f"قاطع الدائرة '{self.name}' انتقل من {old_state.value} إلى {new_state.value}"
        )
        
        await self.event_bus.publish(
            EventType.CIRCUIT_STATE_CHANGED,
            {
                "name": self.name,
                "old_state": old_state.value,
                "new_state": new_state.value,
            },
        )
    
    async def call(self, func: Callable[..., T], *args: Any, **kwargs: Any) -> T:
        """
        تنفيذ دالة عبر قاطع الدائرة.
        
        Args:
            func: الدالة المراد تنفيذها
            *args: معاملات الموضع
            **kwargs: معاملات الكلمات المفتاحية
        
        Returns:
            نتيجة الدالة
        
        Raises:
            CircuitBreakerError: إذا كان القاطع في حالة Open
        """
        async with self._lock:
            await self._check_state_transition()
            
            if self._state == CircuitState.OPEN:
                self._stats.rejected_calls += 1
                logger.warning(f"قاطع الدائرة '{self.name}' مفتوح - رُفضت المكالمة")
                raise CircuitBreakerError(
                    f"Circuit breaker '{self.name}' is open"
                )
            
            if self._state == CircuitState.HALF_OPEN:
                if self._half_open_calls >= self.config.half_open_max_calls:
                    self._stats.rejected_calls += 1
                    logger.warning(
                        f"قاطع الدائرة '{self.name}' في Half-Open - تم الوصول للحد الأقصى"
                    )
                    raise CircuitBreakerError(
                        f"Circuit breaker '{self.name}' half-open max calls reached"
                    )
                self._half_open_calls += 1
        
        self._stats.total_calls += 1
        
        try:
            result = await func(*args, **kwargs) if asyncio.iscoroutinefunction(func) else func(*args, **kwargs)
            await self._on_success()
            return result
        except Exception as e:
            if isinstance(e, self.config.excluded_exceptions):
                # استثناء مستثنى، لا يُحتسب كفشل
                raise
            await self._on_failure()
            raise
    
    async def _on_success(self) -> None:
        """معالجة المكالمة الناجحة."""
        self._stats.successful_calls += 1
        self._stats.last_success_time = time.time()
        self._stats.consecutive_failures = 0
        self._stats.consecutive_successes += 1
        
        if self._state == CircuitState.HALF_OPEN:
            if self._stats.consecutive_successes >= self.config.success_threshold:
                await self._transition_to(CircuitState.CLOSED)
    
    async def _on_failure(self) -> None:
        """معالجة المكالمة الفاشلة."""
        self._stats.failed_calls += 1
        self._stats.last_failure_time = time.time()
        self._stats.consecutive_successes = 0
        self._stats.consecutive_failures += 1
        
        if self._state == CircuitState.CLOSED:
            if self._stats.consecutive_failures >= self.config.failure_threshold:
                await self._transition_to(CircuitState.OPEN)
        elif self._state == CircuitState.HALF_OPEN:
            # فشل في Half-Open، العودة إلى Open
            await self._transition_to(CircuitState.OPEN)
    
    def reset(self) -> None:
        """إعادة تعيين القاطع إلى حالته الأولية."""
        self._state = CircuitState.CLOSED
        self._stats = CircuitStats()
        self._last_state_change = time.time()
        self._half_open_calls = 0
        logger.info(f"قاطع الدائرة '{self.name}' أُعيد تعيينه")
    
    def get_info(self) -> dict[str, Any]:
        """
        الحصول على معلومات القاطع.
        
        Returns:
            قاموس بمعلومات القاطع
        """
        return {
            "name": self.name,
            "state": self._state.value,
            "stats": {
                "total_calls": self._stats.total_calls,
                "successful_calls": self._stats.successful_calls,
                "failed_calls": self._stats.failed_calls,
                "rejected_calls": self._stats.rejected_calls,
                "consecutive_failures": self._stats.consecutive_failures,
                "consecutive_successes": self._stats.consecutive_successes,
            },
            "time_in_current_state": time.time() - self._last_state_change,
        }


class CircuitBreakerRegistry:
    """
    سجل قواطع الدائرة.
    
    يُدير مجموعة من قواطع الدائرة ويُوفر وصولاً مركزياً إليها.
    """
    
    _instance: Optional['CircuitBreakerRegistry'] = None
    
    def __new__(cls) -> 'CircuitBreakerRegistry':
        if cls._instance is None:
            cls._instance = super().__new__(cls)
            cls._instance._breakers: dict[str, CircuitBreaker] = {}
        return cls._instance
    
    def get_or_create(
        self,
        name: str,
        config: Optional[CircuitBreakerConfig] = None,
    ) -> CircuitBreaker:
        """
        الحصول على قاطع أو إنشاء واحد جديد.
        
        Args:
            name: اسم القاطع
            config: التكوين
        
        Returns:
            قاطع الدائرة
        """
        if name not in self._breakers:
            self._breakers[name] = CircuitBreaker(name=name, config=config)
            logger.info(f"تم إنشاء قاطع دائرة جديد: {name}")
        return self._breakers[name]
    
    def get(self, name: str) -> Optional[CircuitBreaker]:
        """
        الحصول على قاطع بالاسم.
        
        Args:
            name: اسم القاطع
        
        Returns:
            قاطع الدائرة أو None إذا لم يوجد
        """
        return self._breakers.get(name)
    
    def get_all_stats(self) -> dict[str, Any]:
        """
        الحصول على إحصائيات جميع القواطع.
        
        Returns:
            قاموس بإحصائيات جميع القواطع
        """
        return {name: breaker.get_info() for name, breaker in self._breakers.items()}
    
    def reset_all(self) -> None:
        """إعادة تعيين جميع القواطع."""
        for breaker in self._breakers.values():
            breaker.reset()


def circuit_breaker(
    name: str,
    config: Optional[CircuitBreakerConfig] = None,
) -> Callable[[Callable[..., T]], Callable[..., T]]:
    """
    مزين لتطبيق قاطع الدائرة على الدوال.
    
    Args:
        name: اسم القاطع
        config: التكوين
    
    Returns:
        المزين الجاهز للاستخدام
    """
    registry = CircuitBreakerRegistry()
    breaker = registry.get_or_create(name, config)
    
    def decorator(func: Callable[..., T]) -> Callable[..., T]:
        @wraps(func)
        async def wrapper(*args: Any, **kwargs: Any) -> T:
            return await breaker.call(func, *args, **kwargs)
        return wrapper
    return decorator