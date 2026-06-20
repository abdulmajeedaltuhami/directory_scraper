"""
مدير البروكسي - Proxy Manager

يُدير مجموعة من البروكسيات مع تتبع الأداء (زمن الاستجابة، معدل النجاح، معدل الحظر)
ويُطبق دوران مرجح بناءً على النقاط.
"""

import asyncio
import time
import random
from typing import Optional, Any
from dataclasses import dataclass, field
from enum import Enum
from collections import defaultdict

from loguru import logger

from core.event_bus import EventBus, EventType
from core.config import settings
from observability.logger import setup_logging

# إعداد التسجيل
setup_logging()


class ProxyStatus(Enum):
    """حالة البروكسي."""
    
    ACTIVE = "active"
    SUSPECTED = "suspected"  # مشبوه، أداء ضعيف
    BANNED = "banned"  # محظور
    DEAD = "dead"  # ميت لا يستجيب


@dataclass
class ProxyInfo:
    """معلومات البروكسي."""
    
    url: str
    protocol: str = "http"
    country: Optional[str] = None
    anonymity_level: str = "elite"  # elite, anonymous, transparent
    
    # إحصائيات الأداء
    success_count: int = 0
    failure_count: int = 0
    timeout_count: int = 0
    ban_count: int = 0
    
    # قياسات الوقت
    avg_latency_ms: float = 0.0
    last_used: Optional[float] = None
    last_success: Optional[float] = None
    last_failure: Optional[float] = None
    
    # الحالة
    status: ProxyStatus = ProxyStatus.ACTIVE
    cooldown_until: Optional[float] = None
    
    @property
    def total_requests(self) -> int:
        """إجمالي الطلبات."""
        return self.success_count + self.failure_count
    
    @property
    def success_rate(self) -> float:
        """معدل النجاح."""
        if self.total_requests == 0:
            return 1.0
        return self.success_count / self.total_requests
    
    @property
    def ban_rate(self) -> float:
        """معدل الحظر."""
        if self.total_requests == 0:
            return 0.0
        return self.ban_count / self.total_requests
    
    @property
    def score(self) -> float:
        """
        نقطة البروكسي (0-100).
        
        تُحسب بناءً على معدل النجاح، زمن الاستجابة، ومعدل الحظر.
        """
        # وزن معدل النجاح: 50%
        success_score = self.success_rate * 50
        
        # وزن زمن الاستجابة: 30% (أقل زمن = نقاط أكثر)
        latency_score = max(0, 30 - (self.avg_latency_ms / 100))
        
        # وزن معدل الحظر: 20% (أقل حظر = نقاط أكثر)
        ban_score = (1 - self.ban_rate) * 20
        
        return min(100, max(0, success_score + latency_score + ban_score))
    
    def to_dict(self) -> dict[str, Any]:
        """تحويل إلى قاموس."""
        return {
            "url": self.url,
            "protocol": self.protocol,
            "country": self.country,
            "status": self.status.value,
            "success_rate": self.success_rate,
            "ban_rate": self.ban_rate,
            "avg_latency_ms": self.avg_latency_ms,
            "score": self.score,
            "total_requests": self.total_requests,
        }


class ProxyManager:
    """
    مدير مجموعة البروكسيات.
    
    يُوفر دوران ذكي للبروكسيات بناءً على الأداء والنقاط،
    مع تتبع تلقائي للحالات الفاشلة.
    
    Attributes:
        event_bus: ناشر الأحداث
        proxies: قاموس البروكسيات
    """
    
    _instance: Optional['ProxyManager'] = None
    
    def __new__(cls) -> 'ProxyManager':
        if cls._instance is None:
            cls._instance = super().__new__(cls)
            cls._instance._proxies: dict[str, ProxyInfo] = {}
            cls._instance._lock = asyncio.Lock()
            cls._instance._current_index = 0
            cls._instance._event_bus = EventBus.get_instance()
        return cls._instance
    
    async def initialize_from_config(self) -> None:
        """تهيئة البروكسيات من الإعدادات."""
        proxy_urls = settings.PROXY_LIST or []
        for proxy_url in proxy_urls:
            await self.add_proxy(proxy_url)
        logger.info(f"تم تهيئة {len(self._proxies)} بروكسي")
    
    async def add_proxy(
        self,
        url: str,
        protocol: str = "http",
        country: Optional[str] = None,
    ) -> None:
        """
        إضافة بروكسي جديد.
        
        Args:
            url: عنوان البروكسي
            protocol: البروتوكول (http, https, socks5)
            country: الدولة
        """
        async with self._lock:
            if url not in self._proxies:
                self._proxies[url] = ProxyInfo(
                    url=url,
                    protocol=protocol,
                    country=country,
                )
                logger.info(f"أُضيف بروكسي جديد: {url}")
                await self._event_bus.publish(
                    EventType.PROXY_ADDED,
                    {"url": url, "protocol": protocol},
                )
    
    async def remove_proxy(self, url: str) -> None:
        """
        إزالة بروكسي.
        
        Args:
            url: عنوان البروكسي
        """
        async with self._lock:
            if url in self._proxies:
                del self._proxies[url]
                logger.info(f"أُزيل البروكسي: {url}")
                await self._event_bus.publish(
                    EventType.PROXY_REMOVED,
                    {"url": url},
                )
    
    async def get_proxy(self, exclude: Optional[list[str]] = None) -> Optional[ProxyInfo]:
        """
        الحصول على بروكسي باستخدام الدوران المرجح.
        
        Args:
            exclude: قائمة عناوين البروكسيات لاستبعادها
        
        Returns:
            معلومات البروكسي أو None إذا لم يتوفر
        """
        async with self._lock:
            exclude = exclude or []
            
            # تصفية البروكسيات المتاحة
            available_proxies = [
                p for p in self._proxies.values()
                if p.url not in exclude
                and p.status in (ProxyStatus.ACTIVE, ProxyStatus.SUSPECTED)
                and (p.cooldown_until is None or time.time() > p.cooldown_until)
            ]
            
            if not available_proxies:
                logger.warning("لا توجد بروكسيات متاحة")
                return None
            
            # اختيار مرجح بناءً على النقاط
            total_score = sum(p.score for p in available_proxies)
            if total_score == 0:
                selected = random.choice(available_proxies)
            else:
                r = random.uniform(0, total_score)
                cumulative = 0
                selected = available_proxies[-1]
                for proxy in available_proxies:
                    cumulative += proxy.score
                    if r <= cumulative:
                        selected = proxy
                        break
            
            selected.last_used = time.time()
            self._current_index = (self._current_index + 1) % len(available_proxies)
            
            return selected
    
    async def report_success(
        self,
        url: str,
        latency_ms: float,
    ) -> None:
        """
        الإبلاغ عن طلب ناجح.
        
        Args:
            url: عنوان البروكسي
            latency_ms: زمن الاستجابة بالمللي ثانية
        """
        async with self._lock:
            if url not in self._proxies:
                return
            
            proxy = self._proxies[url]
            proxy.success_count += 1
            proxy.last_success = time.time()
            
            # تحديث متوسط زمن الاستجابة (Moving Average)
            n = proxy.success_count
            proxy.avg_latency_ms = ((proxy.avg_latency_ms * (n - 1)) + latency_ms) / n
            
            # تحسين الحالة إذا كانت مشبوهة
            if proxy.status == ProxyStatus.SUSPECTED:
                if proxy.success_rate > 0.8:
                    proxy.status = ProxyStatus.ACTIVE
                    logger.info(f"البروكسي {url} عاد للحالة النشطة")
            
            await self._event_bus.publish(
                EventType.PROXY_SUCCESS,
                {"url": url, "latency_ms": latency_ms},
            )
    
    async def report_failure(
        self,
        url: str,
        failure_type: str = "unknown",
    ) -> None:
        """
        الإبلاغ عن طلب فاشل.
        
        Args:
            url: عنوان البروكسي
            failure_type: نوع الفشل (timeout, connection, ban)
        """
        async with self._lock:
            if url not in self._proxies:
                return
            
            proxy = self._proxies[url]
            proxy.failure_count += 1
            proxy.last_failure = time.time()
            
            if failure_type == "timeout":
                proxy.timeout_count += 1
            elif failure_type == "ban":
                proxy.ban_count += 1
                await self._handle_ban(proxy)
            
            # تدهور الحالة
            if proxy.status == ProxyStatus.ACTIVE:
                if proxy.success_rate < 0.5 or proxy.ban_rate > 0.3:
                    proxy.status = ProxyStatus.SUSPECTED
                    logger.warning(f"البروكسي {url} أصبح مشبوهاً")
            
            await self._event_bus.publish(
                EventType.PROXY_FAILURE,
                {"url": url, "failure_type": failure_type},
            )
    
    async def _handle_ban(self, proxy: ProxyInfo) -> None:
        """
        معالجة حظر البروكسي.
        
        Args:
            proxy: معلومات البروكسي
        """
        if proxy.ban_rate > 0.5:
            proxy.status = ProxyStatus.BANNED
            proxy.cooldown_until = time.time() + 3600  # ساعة واحدة
            logger.error(f"البروكسي {proxy.url} مُحظور -Cooldown لمدة ساعة")
            await self._event_bus.publish(
                EventType.PROXY_BANNED,
                {"url": proxy.url, "ban_rate": proxy.ban_rate},
            )
    
    async def mark_proxy_dead(self, url: str) -> None:
        """
        وضع علامة "ميت" على بروكسي.
        
        Args:
            url: عنوان البروكسي
        """
        async with self._lock:
            if url in self._proxies:
                proxy = self._proxies[url]
                proxy.status = ProxyStatus.DEAD
                logger.error(f"البروكسي {url} مات")
                await self._event_bus.publish(
                    EventType.PROXY_DEAD,
                    {"url": url},
                )
    
    async def reset_proxy(self, url: str) -> None:
        """
        إعادة تعيين حالة بروكسي.
        
        Args:
            url: عنوان البروكسي
        """
        async with self._lock:
            if url in self._proxies:
                proxy = self._proxies[url]
                proxy.status = ProxyStatus.ACTIVE
                proxy.cooldown_until = None
                proxy.success_count = 0
                proxy.failure_count = 0
                proxy.ban_count = 0
                logger.info(f"أُعيد تعيين البروكسي {url}")
    
    def get_all_proxies(self) -> list[ProxyInfo]:
        """الحصول على جميع البروكسيات."""
        return list(self._proxies.values())
    
    def get_stats(self) -> dict[str, Any]:
        """
        الحصول على إحصائيات المجموعة.
        
        Returns:
            قاموس بالإحصائيات
        """
        proxies = list(self._proxies.values())
        return {
            "total_proxies": len(proxies),
            "active": sum(1 for p in proxies if p.status == ProxyStatus.ACTIVE),
            "suspected": sum(1 for p in proxies if p.status == ProxyStatus.SUSPECTED),
            "banned": sum(1 for p in proxies if p.status == ProxyStatus.BANNED),
            "dead": sum(1 for p in proxies if p.status == ProxyStatus.DEAD),
            "avg_success_rate": (
                sum(p.success_rate for p in proxies) / max(1, len(proxies))
            ),
            "avg_score": sum(p.score for p in proxies) / max(1, len(proxies)),
        }
    
    async def cleanup_dead_proxies(self, max_age_hours: int = 24) -> None:
        """
        تنظيف البروكسيات الميتة القديمة.
        
        Args:
            max_age_hours: العمر الأقصى بالساعات قبل الإزالة
        """
        async with self._lock:
            now = time.time()
            to_remove = []
            
            for url, proxy in self._proxies.items():
                if proxy.status == ProxyStatus.DEAD:
                    if proxy.last_failure:
                        age_hours = (now - proxy.last_failure) / 3600
                        if age_hours > max_age_hours:
                            to_remove.append(url)
            
            for url in to_remove:
                del self._proxies[url]
                logger.info(f"أُزيل البروكسي الميت {url}")