"""
بصمة الطلب - Request Fingerprint

توليد بصمات فريدة للطلبات باستخدام SHA256 لمنع التكرار
وتتبع الطلبات المُرسَلة.
"""

import hashlib
import json
import time
from typing import Optional, Any
from dataclasses import dataclass
from collections import OrderedDict

from loguru import logger

from core.event_bus import EventBus, EventType
from observability.logger import setup_logging

# إعداد التسجيل
setup_logging()


@dataclass
class FingerprintEntry:
    """مدخل بصمة الطلب."""
    
    fingerprint: str
    url: str
    method: str
    timestamp: float
    request_count: int = 1
    
    def to_dict(self) -> dict[str, Any]:
        """تحويل إلى قاموس."""
        return {
            "fingerprint": self.fingerprint,
            "url": self.url,
            "method": self.method,
            "timestamp": self.timestamp,
            "request_count": self.request_count,
        }


class RequestFingerprint:
    """
    مولد ومدير بصمات الطلبات.
    
    يُولد بصمات فريدة للطلبات بناءً على URL + Method + Body
    ويُخزنها للكشف عن التكرار.
    
    Attributes:
        event_bus: ناشر الأحداث
        fingerprints: قاموس البصمات المخزنة
    """
    
    _instance: Optional['RequestFingerprint'] = None
    
    def __new__(cls) -> 'RequestFingerprint':
        if cls._instance is None:
            cls._instance = super().__new__(cls)
            cls._instance._fingerprints: OrderedDict[str, FingerprintEntry] = OrderedDict()
            cls._instance._lock = asyncio.Lock()
            cls._instance._event_bus = EventBus.get_instance()
            cls._instance._max_size = 100000  # حد أقصى للبصمات
        return cls._instance
    
    async def generate(
        self,
        url: str,
        method: str = "GET",
        body: Optional[bytes] = None,
        headers: Optional[dict[str, str]] = None,
    ) -> str:
        """
        توليد بصمة فريدة للطلب.
        
        Args:
            url: عنوان الطلب
            method: طريقة HTTP
            body: جسم الطلب
            headers: ترويسات الطلب (اختياري)
        
        Returns:
            البصمة كسلسلة سداسية عشرية
        """
        # تطبيع URL
        normalized_url = self._normalize_url(url)
        
        # تطبيع الطريقة
        normalized_method = method.upper()
        
        # تحضير البيانات للبصمة
        data_parts = [
            normalized_method,
            normalized_url,
        ]
        
        # إضافة الجسم إذا وجد
        if body:
            if isinstance(body, bytes):
                body_str = body.decode('utf-8', errors='ignore')
            else:
                body_str = str(body)
            data_parts.append(body_str)
        
        # إضافة بعض الترويسات المهمة (اختياري)
        if headers:
            important_headers = ['content-type', 'accept', 'accept-language']
            for header in important_headers:
                if header in headers:
                    data_parts.append(f"{header}:{headers[header]}")
        
        # دمج البيانات
        data_string = '|'.join(data_parts)
        
        # توليد البصمة
        fingerprint = hashlib.sha256(data_string.encode('utf-8')).hexdigest()
        
        return fingerprint
    
    def _normalize_url(self, url: str) -> str:
        """
        تطبيع URL لإزالة الاختلافات غير المهمة.
        
        Args:
            url: العنوان
        
        Returns:
            URL مُطبع
        """
        from urllib.parse import urlparse, parse_qs, urlencode, urlunparse
        
        parsed = urlparse(url)
        
        # تطقيم المسار
        path = parsed.path.rstrip('/')
        
        # تطبيع المعاملات (ترتيب أبجدي)
        query_params = parse_qs(parsed.query, keep_blank_values=True)
        sorted_query = urlencode(sorted(query_params.items()), doseq=True)
        
        # إعادة البناء
        normalized = urlunparse((
            parsed.scheme.lower(),
            parsed.netloc.lower(),
            path,
            parsed.params,
            sorted_query,
            '',  # إزالة fragment
        ))
        
        return normalized
    
    async def is_duplicate(
        self,
        fingerprint: str,
        ttl_seconds: Optional[int] = None,
    ) -> bool:
        """
        التحقق مما إذا كانت البصمة مكررة.
        
        Args:
            fingerprint: البصمة للتحقق
            ttl_seconds: الوقت الأقصى لاعتبار البصمة صالحة
        
        Returns:
            True إذا كانت مكررة، False otherwise
        """
        async with self._lock:
            if fingerprint not in self._fingerprints:
                return False
            
            entry = self._fingerprints[fingerprint]
            
            # التحقق من TTL
            if ttl_seconds:
                age = time.time() - entry.timestamp
                if age > ttl_seconds:
                    # انتهت صلاحية البصمة
                    del self._fingerprints[fingerprint]
                    return False
            
            # تحديث عدد المحاولات
            entry.request_count += 1
            
            return True
    
    async def mark_seen(
        self,
        url: str,
        method: str = "GET",
        body: Optional[bytes] = None,
    ) -> str:
        """
        وضع علامة "شوهد" على طلب.
        
        Args:
            url: العنوان
            method: الطريقة
            body: الجسم
        
        Returns:
            البصمة المُولدة
        """
        fingerprint = await self.generate(url, method, body)
        
        async with self._lock:
            if fingerprint in self._fingerprints:
                self._fingerprints[fingerprint].request_count += 1
                # نقل للأحدث
                self._fingerprints.move_to_end(fingerprint)
            else:
                # إدارة الحجم الأقصى
                if len(self._fingerprints) >= self._max_size:
                    # حذف الأقدم
                    self._fingerprints.popitem(last=False)
                
                self._fingerprints[fingerprint] = FingerprintEntry(
                    fingerprint=fingerprint,
                    url=url,
                    method=method.upper(),
                    timestamp=time.time(),
                )
            
            await self._event_bus.publish(
                EventType.REQUEST_FINGERPRINTED,
                {"fingerprint": fingerprint, "url": url},
            )
        
        return fingerprint
    
    async def get_fingerprint_info(self, fingerprint: str) -> Optional[FingerprintEntry]:
        """
        الحصول على معلومات بصمة.
        
        Args:
            fingerprint: البصمة
        
        Returns:
            معلومات البصمة أو None
        """
        return self._fingerprints.get(fingerprint)
    
    async def clear_old(self, max_age_seconds: int = 3600) -> int:
        """
        مسح البصمات القديمة.
        
        Args:
            max_age_seconds: العمر الأقصى بالثواني
        
        Returns:
            عدد البصمات المحذوفة
        """
        async with self._lock:
            now = time.time()
            to_remove = []
            
            for fp, entry in self._fingerprints.items():
                if now - entry.timestamp > max_age_seconds:
                    to_remove.append(fp)
            
            for fp in to_remove:
                del self._fingerprints[fp]
            
            if to_remove:
                logger.debug(f"أُزيلت {len(to_remove)} بصمة قديمة")
            
            return len(to_remove)
    
    def get_stats(self) -> dict[str, Any]:
        """
        الحصول على إحصائيات البصمات.
        
        Returns:
            قاموس بالإحصائيات
        """
        now = time.time()
        entries = list(self._fingerprints.values())
        
        # حساب البصمات في آخر ساعة
        recent_count = sum(
            1 for e in entries if now - e.timestamp < 3600
        )
        
        # حساب إجمالي الطلبات المكررة
        duplicate_requests = sum(
            e.request_count - 1 for e in entries if e.request_count > 1
        )
        
        return {
            "total_fingerprints": len(entries),
            "recent_fingerprints_1h": recent_count,
            "duplicate_requests": duplicate_requests,
            "max_size": self._max_size,
            "utilization": len(entries) / self._max_size,
        }
    
    async def reset(self) -> None:
        """إعادة تعيين جميع البصمات."""
        async with self._lock:
            self._fingerprints.clear()
            logger.info("أُعيد تعيين بصمات الطلبات")


# استيراد asyncio في الأعلى
import asyncio