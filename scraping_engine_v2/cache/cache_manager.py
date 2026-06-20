"""
مدير الذاكرة المؤقتة (Cache) باستخدام خوارزمية LRU.

يوفر تخزيناً مؤقتاً سريعاً للاستجابات والصفحات المُحللة
لتجنب إعادة المعالجة وتحسين الأداء.
"""

import asyncio
from collections import OrderedDict
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from typing import Any, Optional, Generic, TypeVar

from loguru import logger

from core.config import settings


T = TypeVar('T')


@dataclass
class CacheEntry(Generic[T]):
    """
    مدخلة في الذاكرة المؤقتة.
    
    Attributes:
        value: القيمة المخزنة.
        created_at: وقت الإنشاء.
        expires_at: وقت الانتهاء.
        access_count: عدد مرات الوصول.
        last_accessed: آخر وقت وصول.
    """
    value: T
    created_at: datetime = field(default_factory=datetime.now)
    expires_at: Optional[datetime] = None
    access_count: int = 0
    last_accessed: Optional[datetime] = None
    
    def is_expired(self) -> bool:
        """التحقق من انتهاء صلاحية المدخلة."""
        if self.expires_at is None:
            return False
        return datetime.now() > self.expires_at
    
    def touch(self) -> None:
        """تحديث وقت الوصول الأخير وعدد المرات."""
        self.access_count += 1
        self.last_accessed = datetime.now()


class LRUCache(Generic[T]):
    """
    ذاكرة مؤقتة LRU (Least Recently Used) غير متزامنة.
    
    تدعم TTL (Time To Live) وحد أقصى للحجم.
    """
    
    def __init__(
        self,
        max_size: int = 1000,
        default_ttl_seconds: Optional[int] = None
    ):
        """
        تهيئة الذاكرة المؤقتة.
        
        Args:
            max_size: الحد الأقصى لعدد المدخلات.
            default_ttl_seconds: الوقت الافتراضي للانتهاء بالثواني.
        """
        self.max_size = max_size
        self.default_ttl = (
            timedelta(seconds=default_ttl_seconds)
            if default_ttl_seconds
            else None
        )
        self._cache: OrderedDict[str, CacheEntry[T]] = OrderedDict()
        self._lock = asyncio.Lock()
    
    async def get(self, key: str) -> Optional[T]:
        """
        جلب قيمة من الذاكرة المؤقتة.
        
        Args:
            key: مفتاح القيمة.
            
        Returns:
            T | None: القيمة أو None إذا لم توجد أو انتهت صلاحيتها.
        """
        async with self._lock:
            if key not in self._cache:
                return None
            
            entry = self._cache[key]
            
            # التحقق من الانتهاء
            if entry.is_expired():
                del self._cache[key]
                logger.debug(f"Cache miss (expired): {key}")
                return None
            
            # نقل إلى النهاية (أحدث استخدام)
            self._cache.move_to_end(key)
            entry.touch()
            
            logger.debug(f"Cache hit: {key} (access_count={entry.access_count})")
            return entry.value
    
    async def set(
        self,
        key: str,
        value: T,
        ttl_seconds: Optional[int] = None
    ) -> None:
        """
        تخزين قيمة في الذاكرة المؤقتة.
        
        Args:
            key: مفتاح القيمة.
            value: القيمة للتخزين.
            ttl_seconds: وقت الانتهاء بالثواني (يستخدم الافتراضي إذا لم يُحدد).
        """
        async with self._lock:
            # حساب وقت الانتهاء
            expires_at = None
            ttl = ttl_seconds if ttl_seconds is not None else (
                self.default_ttl.total_seconds() if self.default_ttl else None
            )
            
            if ttl:
                expires_at = datetime.now() + timedelta(seconds=ttl)
            
            # إنشاء المدخلة
            entry = CacheEntry(
                value=value,
                expires_at=expires_at
            )
            
            # إذا كان المفتاح موجوداً، تحديثه
            if key in self._cache:
                self._cache[key] = entry
                self._cache.move_to_end(key)
                logger.debug(f"Cache updated: {key}")
                return
            
            # التحقق من الحد الأقصى
            while len(self._cache) >= self.max_size:
                # حذف أقدم مدخلة
                oldest_key = next(iter(self._cache))
                del self._cache[oldest_key]
                logger.debug(f"Cache evicted: {oldest_key}")
            
            # إضافة المدخلة الجديدة
            self._cache[key] = entry
            logger.debug(f"Cache set: {key} (ttl={ttl})")
    
    async def delete(self, key: str) -> bool:
        """
        حذف قيمة من الذاكرة المؤقتة.
        
        Args:
            key: مفتاح القيمة.
            
        Returns:
            bool: True إذا تم الحذف.
        """
        async with self._lock:
            if key in self._cache:
                del self._cache[key]
                logger.debug(f"Cache deleted: {key}")
                return True
            return False
    
    async def clear(self) -> None:
        """مسح جميع المدخلات."""
        async with self._lock:
            self._cache.clear()
            logger.info("Cache cleared")
    
    async def contains(self, key: str) -> bool:
        """
        التحقق من وجود مفتاح.
        
        Args:
            key: المفتاح للتحقق.
            
        Returns:
            bool: True إذا وجد.
        """
        async with self._lock:
            if key not in self._cache:
                return False
            
            entry = self._cache[key]
            if entry.is_expired():
                del self._cache[key]
                return False
            
            return True
    
    async def size(self) -> int:
        """
        الحصول على عدد المدخلات.
        
        Returns:
            int: عدد المدخلات.
        """
        async with self._lock:
            return len(self._cache)
    
    async def stats(self) -> dict[str, Any]:
        """
        الحصول على إحصائيات الذاكرة المؤقتة.
        
        Returns:
            dict: إحصائيات الذاكرة المؤقتة.
        """
        async with self._lock:
            total = len(self._cache)
            expired = sum(1 for e in self._cache.values() if e.is_expired())
            total_accesses = sum(e.access_count for e in self._cache.values())
            
            return {
                "size": total,
                "max_size": self.max_size,
                "expired": expired,
                "total_accesses": total_accesses,
                "avg_accesses": total_accesses / total if total > 0 else 0
            }


class CacheManager:
    """
    مدير الذاكرة المؤقتة الرئيسي.
    
    يوفر ذواكر مؤقتة متعددة لأغراض مختلفة.
    """
    
    def __init__(self):
        """تهيئة مدير الذاكرة المؤقتة."""
        self._response_cache = LRUCache[str](
            max_size=settings.CACHE_MAX_SIZE,
            default_ttl_seconds=settings.CACHE_TTL_SECONDS
        )
        self._parsed_cache = LRUCache[dict](
            max_size=settings.PARSED_CACHE_MAX_SIZE,
            default_ttl_seconds=settings.PARSED_CACHE_TTL_SECONDS
        )
        self._selector_cache = LRUCache[list](
            max_size=settings.SELECTOR_CACHE_MAX_SIZE,
            default_ttl_seconds=settings.SELECTOR_CACHE_TTL_SECONDS
        )
        self._initialized = False
    
    async def initialize(self) -> None:
        """تهيئة مدير الذاكرة المؤقتة."""
        if self._initialized:
            return
        
        logger.info("Initializing CacheManager")
        self._initialized = True
    
    async def get_response(self, cache_key: str) -> Optional[str]:
        """
        جلب استجابة مخزنة مؤقتاً.
        
        Args:
            cache_key: مفتاح التخزين المؤقت.
            
        Returns:
            str | None: محتوى الاستجابة.
        """
        return await self._response_cache.get(cache_key)
    
    async def set_response(
        self,
        cache_key: str,
        content: str,
        ttl_seconds: Optional[int] = None
    ) -> None:
        """
        تخزين استجابة في الذاكرة المؤقتة.
        
        Args:
            cache_key: مفتاح التخزين المؤقت.
            content: محتوى الاستجابة.
            ttl_seconds: وقت الانتهاء.
        """
        await self._response_cache.set(cache_key, content, ttl_seconds)
    
    async def get_parsed(self, url: str) -> Optional[dict]:
        """
        جلب بيانات محللة مخزنة مؤقتاً.
        
        Args:
            url: URL الصفحة.
            
        Returns:
            dict | None: البيانات المحللة.
        """
        return await self._parsed_cache.get(url)
    
    async def set_parsed(
        self,
        url: str,
        data: dict,
        ttl_seconds: Optional[int] = None
    ) -> None:
        """
        تخزين بيانات محللة في الذاكرة المؤقتة.
        
        Args:
            url: URL الصفحة.
            data: البيانات المحللة.
            ttl_seconds: وقت الانتهاء.
        """
        await self._parsed_cache.set(url, data, ttl_seconds)
    
    async def get_selectors(self, url_pattern: str) -> Optional[list]:
        """
        جلب selectors مخزنة مؤقتاً.
        
        Args:
            url_pattern: نمط URL.
            
        Returns:
            list | None: قائمة selectors.
        """
        return await self._selector_cache.get(url_pattern)
    
    async def set_selectors(
        self,
        url_pattern: str,
        selectors: list,
        ttl_seconds: Optional[int] = None
    ) -> None:
        """
        تخزين selectors في الذاكرة المؤقتة.
        
        Args:
            url_pattern: نمط URL.
            selectors: قائمة selectors.
            ttl_seconds: وقت الانتهاء.
        """
        await self._selector_cache.set(url_pattern, selectors, ttl_seconds)
    
    async def invalidate_url(self, url: str) -> None:
        """
        إبطال الذاكرة المؤقتة لـ URL معين.
        
        Args:
            url: URL للإبطال.
        """
        await self._response_cache.delete(url)
        await self._parsed_cache.delete(url)
        logger.debug(f"Invalidated cache for URL: {url}")
    
    async def clear_all(self) -> None:
        """مسح جميع الذواكر المؤقتة."""
        await self._response_cache.clear()
        await self._parsed_cache.clear()
        await self._selector_cache.clear()
        logger.info("All caches cleared")
    
    async def get_stats(self) -> dict[str, Any]:
        """
        الحصول على إحصائيات جميع الذواكر المؤقتة.
        
        Returns:
            dict: إحصائيات شاملة.
        """
        return {
            "responses": await self._response_cache.stats(),
            "parsed": await self._parsed_cache.stats(),
            "selectors": await self._selector_cache.stats()
        }
    
    async def close(self) -> None:
        """إغلاق مدير الذاكرة المؤقتة."""
        await self.clear_all()
        self._initialized = False
        logger.info("CacheManager closed")


# Singleton instance
_cache_manager: Optional[CacheManager] = None


def get_cache_manager() -> CacheManager:
    """
    الحصول على نسخة Singleton من CacheManager.
    
    Returns:
        CacheManager: نسخة المدير المفردة.
    """
    global _cache_manager
    if _cache_manager is None:
        _cache_manager = CacheManager()
    return _cache_manager
