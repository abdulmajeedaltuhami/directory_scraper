"""
محدد المعدل - Rate Limiter

يُطبق خوارزمية Token Bucket للتحكم في معدل الطلبات
مع دعم التكيف الديناميكي بناءً على استجابة الخادم.
"""

import asyncio
import time
from typing import Optional, Any
from dataclasses import dataclass
from collections import defaultdict

from loguru import logger

from core.event_bus import EventBus, EventType
from core.config import settings
from observability.logger import setup_logging

# إعداد التسجيل
setup_logging()


@dataclass
class TokenBucket:
    """
    دلو الرموز لمحدد المعدل.
    
    Attributes:
        capacity: السعة القصوى للدلو
        tokens: عدد الرموز الحالية
        refill_rate: معدل إعادة التعبئة (رموز/ثانية)
        last_refill: آخر وقت إعادة تعبئة
    """
    
    capacity: float
    tokens: float
    refill_rate: float
    last_refill: float = 0.0
    
    def __post_init__(self):
        self.last_refill = time.time()
    
    def consume(self, tokens: int = 1) -> bool:
        """
        استهلاك رموز من الدلو.
        
        Args:
            tokens: عدد الرموز المطلوب استهلاكها
        
        Returns:
            True إذا تم الاستهلاك بنجاح، False otherwise
        """
        self._refill()
        
        if self.tokens >= tokens:
            self.tokens -= tokens
            return True
        return False
    
    def _refill(self) -> None:
        """إعادة تعبئة الدلو بناءً على الوقت المنقضي."""
        now = time.time()
        elapsed = now - self.last_refill
        added = elapsed * self.refill_rate
        self.tokens = min(self.capacity, self.tokens + added)
        self.last_refill = now
    
    def time_until_available(self, tokens: int = 1) -> float:
        """
        حساب الوقت حتى تتوفر رموز كافية.
        
        Args:
            tokens: عدد الرموز المطلوبة
        
        Returns:
            الوقت بالثواني
        """
        self._refill()
        
        if self.tokens >= tokens:
            return 0.0
        
        needed = tokens - self.tokens
        return needed / self.refill_rate


class AdaptiveRateLimiter:
    """
    محدد معدل تكيفي للطلبات.
    
    يُطبق Token Bucket مع قدرة على التكيف الديناميكي
    بناءً على معدلات الخطأ وزمن الاستجابة.
    
    Attributes:
        event_bus: ناشر الأحداث
        buckets: قاموس الدلاء لكل نطاق
    """
    
    _instance: Optional['AdaptiveRateLimiter'] = None
    
    def __new__(cls) -> 'AdaptiveRateLimiter':
        if cls._instance is None:
            cls._instance = super().__new__(cls)
            cls._instance._buckets: dict[str, TokenBucket] = {}
            cls._instance._global_bucket: Optional[TokenBucket] = None
            cls._instance._lock = asyncio.Lock()
            cls._instance._event_bus = EventBus.get_instance()
            cls._instance._domain_stats: dict[str, dict[str, Any]] = defaultdict(
                lambda: {"requests": 0, "errors": 0, "avg_latency": 0.0}
            )
        return cls._instance
    
    async def initialize(self) -> None:
        """تهيئة محدد المعدل من الإعدادات."""
        async with self._lock:
            # الدلو العام
            self._global_bucket = TokenBucket(
                capacity=settings.max_concurrent_requests,
                tokens=settings.max_concurrent_requests,
                refill_rate=settings.max_concurrent_requests / 60,  # في الدقيقة
            )
            
            # دلاء النطاقات
            default_capacity = settings.rate_limit_per_domain
            default_refill = default_capacity / 60
            
            logger.info("تم تهيئة محدد المعدل")
    
    def _get_domain_key(self, url: str) -> str:
        """
        استخراج مفتاح النطاق من URL.
        
        Args:
            url: العنوان
        
        Returns:
            مفتاح النطاق
        """
        from urllib.parse import urlparse
        parsed = urlparse(url)
        return parsed.netloc or parsed.path.split('/')[0]
    
    async def acquire(self, url: str, tokens: int = 1) -> bool:
        """
        الحصول على إذن لإرسال طلب.
        
        Args:
            url: عنوان الطلب
            tokens: عدد الرموز المطلوبة
        
        Returns:
            True إذا سُمح، False إذا رُفض
        """
        domain = self._get_domain_key(url)
        
        async with self._lock:
            # إنشاء دلو للنطاق إذا لم يوجد
            if domain not in self._buckets:
                self._buckets[domain] = TokenBucket(
                    capacity=settings.RATE_LIMIT_PER_DOMAIN or 10,
                    tokens=settings.RATE_LIMIT_PER_DOMAIN or 10,
                    refill_rate=(settings.RATE_LIMIT_PER_DOMAIN or 10) / 60,
                )
            
            bucket = self._buckets[domain]
            
            # التحقق من الدلو العام أولاً
            if self._global_bucket and not self._global_bucket.consume(tokens):
                wait_time = self._global_bucket.time_until_available(tokens)
                logger.debug(f"الانتظار {wait_time:.2f}ث للدلو العام")
                return False
            
            # ثم التحقق من دلو النطاق
            if not bucket.consume(tokens):
                wait_time = bucket.time_until_available(tokens)
                logger.debug(f"النطاق {domain} يجب أن ينتظر {wait_time:.2f}ث")
                return False
            
            # تحديث الإحصائيات
            self._domain_stats[domain]["requests"] += 1
            
            return True
    
    async def wait_and_acquire(self, url: str, tokens: int = 1) -> None:
        """
        الانتظار حتى يتوفر إذن ثم الحصول عليه.
        
        Args:
            url: عنوان الطلب
            tokens: عدد الرموز المطلوبة
        """
        while not await self.acquire(url, tokens):
            # حساب وقت الانتظار
            domain = self._get_domain_key(url)
            async with self._lock:
                bucket = self._buckets.get(domain)
                if bucket:
                    wait_time = max(0.1, bucket.time_until_available(tokens))
                elif self._global_bucket:
                    wait_time = max(0.1, self._global_bucket.time_until_available(tokens))
                else:
                    wait_time = 0.1
            
            logger.debug(f"انتظار {wait_time:.2f}ث قبل المحاولة التالية")
            await asyncio.sleep(min(wait_time, 5.0))  # حد أقصى 5 ثواني
    
    async def report_success(self, url: str, latency_ms: float) -> None:
        """
        الإبلاغ عن طلب ناجح.
        
        Args:
            url: عنوان الطلب
            latency_ms: زمن الاستجابة
        """
        domain = self._get_domain_key(url)
        
        async with self._lock:
            stats = self._domain_stats[domain]
            stats["requests"] += 1
            
            # تحديث متوسط زمن الاستجابة
            n = stats["requests"]
            stats["avg_latency"] = ((stats["avg_latency"] * (n - 1)) + latency_ms) / n
            
            # يمكن زيادة المعدل إذا كان الأداء جيداً
            if stats["avg_latency"] < 500 and stats["errors"] / max(1, stats["requests"]) < 0.1:
                await self._increase_rate(domain)
    
    async def report_error(self, url: str, error_type: str = "unknown") -> None:
        """
        الإبلاغ عن خطأ.
        
        Args:
            url: عنوان الطلب
            error_type: نوع الخطأ
        """
        domain = self._get_domain_key(url)
        
        async with self._lock:
            self._domain_stats[domain]["errors"] += 1
            
            # تقليل المعدل عند الأخطاء
            if error_type in ("429", "403", "timeout"):
                await self._decrease_rate(domain)
                
                await self._event_bus.publish(
                    EventType.RATE_LIMIT_ADJUSTED,
                    {
                        "domain": domain,
                        "action": "decreased",
                        "reason": error_type,
                    },
                )
    
    async def _increase_rate(self, domain: str) -> None:
        """
        زيادة معدل النطاق.
        
        Args:
            domain: النطاق
        """
        if domain in self._buckets:
            bucket = self._buckets[domain]
            # زيادة بنسبة 10% كحد أقصى
            new_rate = min(bucket.refill_rate * 1.1, bucket.capacity / 30)
            if new_rate > bucket.refill_rate:
                bucket.refill_rate = new_rate
                logger.debug(f"زِيد معدل {domain} إلى {new_rate:.2f}/ث")
    
    async def _decrease_rate(self, domain: str) -> None:
        """
        تقليل معدل النطاق.
        
        Args:
            domain: النطاق
        """
        if domain in self._buckets:
            bucket = self._buckets[domain]
            # تقليل بنسبة 50%
            bucket.refill_rate = max(bucket.refill_rate * 0.5, 0.1)
            logger.warning(f"قُلِّل معدل {domain} إلى {bucket.refill_rate:.2f}/ث")
    
    def get_stats(self) -> dict[str, Any]:
        """
        الحصول على إحصائيات محدد المعدل.
        
        Returns:
            قاموس بالإحصائيات
        """
        return {
            "domains": len(self._buckets),
            "domain_stats": dict(self._domain_stats),
            "buckets": {
                domain: {
                    "tokens": bucket.tokens,
                    "capacity": bucket.capacity,
                    "refill_rate": bucket.refill_rate,
                }
                for domain, bucket in self._buckets.items()
            },
        }
    
    async def reset_domain(self, domain: str) -> None:
        """
        إعادة تعيين معدل نطاق.
        
        Args:
            domain: النطاق
        """
        async with self._lock:
            if domain in self._buckets:
                bucket = self._buckets[domain]
                bucket.tokens = bucket.capacity
                bucket.refill_rate = bucket.capacity / 60
                self._domain_stats[domain] = {"requests": 0, "errors": 0, "avg_latency": 0.0}
                logger.info(f"أُعيد تعيين معدل النطاق {domain}")