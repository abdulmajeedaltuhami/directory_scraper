"""
كاشف أنظمة الحماية والبوتات.

يكتشف صفحات التحديات (Cloudflare, DataDome, Akamai)
ويحدد حالات الحظر والاستجابات المشبوهة.
"""

import re
from dataclasses import dataclass
from enum import Enum, auto
from typing import Optional

from loguru import logger


class BotDetectionType(Enum):
    """أنواع أنظمة البوتات المكتشفة."""
    CLOUDFLARE = auto()
    DATADOME = auto()
    AKAMAI = auto()
    PERIMETERX = auto()
    IMPERVA = auto()
    GOOGLE_RECAPTCHA = auto()
    HCAPTCHA = auto()
    FUN_CAPTCHA = auto()
    UNKNOWN = auto()


@dataclass
class DetectionResult:
    """
    نتيجة كشف نظام الحماية.
    
    Attributes:
        is_bot_detected: هل تم كشف نظام حماية.
        detection_type: نوع النظام المكتشف.
        confidence: درجة الثقة (0-1).
        reason: سبب الكشف.
        status_code: كود الحالة HTTP.
    """
    is_bot_detected: bool
    detection_type: Optional[BotDetectionType] = None
    confidence: float = 0.0
    reason: str = ""
    status_code: int = 200


class AntiBotDetector:
    """
    كاشف أنظمة الحماية والبوتات.
    
    يحلل الاستجابات للكشف عن:
    - صفحات تحدي Cloudflare
    - حماية DataDome
    - حماية Akamai
    - اختبارات CAPTCHA المختلفة
    - حالات الحظر (403, 429, 503)
    """
    
    # أنماط Cloudflare
    CLOUDFLARE_PATTERNS = [
        re.compile(r'cloudflare[-_]?(challenge|verify|bypass)', re.IGNORECASE),
        re.compile(r'checking your browser', re.IGNORECASE),
        re.compile(r'please wait while we verify', re.IGNORECASE),
        re.compile(r'ray id:', re.IGNORECASE),
        re.compile(r'<span class="cf-error-code">\s*10[0-9]\s*</span>', re.IGNORECASE),
        re.compile(r'data-cf-settings', re.IGNORECASE),
        re.compile(r'/cdn-cgi/chk_platform', re.IGNORECASE),
        re.compile(r'Just a moment', re.IGNORECASE),
    ]
    
    # أنماط DataDome
    DATADOME_PATTERNS = [
        re.compile(r'datadome', re.IGNORECASE),
        re.compile(r'captcha\.datadome\.', re.IGNORECASE),
        re.compile(r'geoip\.datadome\.', re.IGNORECASE),
        re.compile(r'>blocked by datadome<', re.IGNORECASE),
    ]
    
    # أنماط Akamai
    AKAMAI_PATTERNS = [
        re.compile(r'akamai', re.IGNORECASE),
        re.compile(r'access denied', re.IGNORECASE),
        re.compile(r'client ip address', re.IGNORECASE),
        re.compile(r'reference #[a-f0-9]+', re.IGNORECASE),
        re.compile(r'\.akamaihd\.net', re.IGNORECASE),
    ]
    
    # أنماط PerimeterX
    PERIMETERX_PATTERNS = [
        re.compile(r'perimeterx', re.IGNORECASE),
        re.compile(r'px[_-]?checkpoint', re.IGNORECASE),
        re.compile(r'_pxChk', re.IGNORECASE),
        re.compile(r'pxClient', re.IGNORECASE),
    ]
    
    # أنماط Imperva
    IMPERVA_PATTERNS = [
        re.compile(r'imperva', re.IGNORECASE),
        re.compile(r'incapsula', re.IGNORECASE),
        re.compile(r'visid_incap', re.IGNORECASE),
        re.compile(r'incap_ses', re.IGNORECASE),
    ]
    
    # أنماط CAPTCHA
    CAPTCHA_PATTERNS = [
        re.compile(r'recaptcha', re.IGNORECASE),
        re.compile(r'www\.recaptcha\.net', re.IGNORECASE),
        re.compile(r'hcaptcha', re.IGNORECASE),
        re.compile(r'hcaptcha\.com', re.IGNORECASE),
        re.compile(r'funCaptcha', re.IGNORECASE),
        re.compile(r'arkose', re.IGNORECASE),
        re.compile(r'turnstile', re.IGNORECASE),
        re.compile(r'challenges?\.cloudflare\.com', re.IGNORECASE),
    ]
    
    # نصوص تشير إلى حظر
    BLOCKED_TEXTS = [
        "access denied",
        "forbidden",
        "you have been blocked",
        "too many requests",
        "rate limit exceeded",
        "ip banned",
        "unauthorized",
        "permission denied",
        "not allowed",
        "security check",
        "automated access detected",
        "bot detected",
        "suspicious activity",
    ]
    
    def __init__(self):
        """تهيئة الكاشف."""
        pass
    
    def detect(
        self,
        content: str,
        status_code: int,
        headers: Optional[dict] = None
    ) -> DetectionResult:
        """
        كشف أنظمة الحماية في استجابة.
        
        Args:
            content: محتوى الاستجابة (HTML/Text).
            status_code: كود الحالة HTTP.
            headers: ترويسات الاستجابة (اختياري).
            
        Returns:
            DetectionResult: نتيجة الكشف.
        """
        # التحقق من أكواد الحظر أولاً
        if status_code in (403, 405, 429, 503):
            return DetectionResult(
                is_bot_detected=True,
                confidence=0.9,
                reason=f"HTTP status code {status_code} indicates blocking",
                status_code=status_code
            )
        
        # تحليل الترويسات
        if headers:
            header_result = self._check_headers(headers)
            if header_result.is_bot_detected:
                return header_result
        
        # تحليل المحتوى
        content_result = self._check_content(content)
        if content_result.is_bot_detected:
            content_result.status_code = status_code
            return content_result
        
        # التحقق من النصوص المحظورة
        text_result = self._check_blocked_texts(content)
        if text_result.is_bot_detected:
            text_result.status_code = status_code
            return text_result
        
        # لا يوجد كشف
        return DetectionResult(
            is_bot_detected=False,
            status_code=status_code
        )
    
    def _check_headers(self, headers: dict) -> DetectionResult:
        """
        كشف أنظمة الحماية من الترويسات.
        
        Args:
            headers: ترويسات HTTP.
            
        Returns:
            DetectionResult: نتيجة الكشف.
        """
        headers_str = str(headers).lower()
        
        # Cloudflare headers
        if 'cf-' in headers_str or 'cloudflare' in headers_str:
            if any(k.lower().startswith('cf-') for k in headers.keys()):
                cf_chl = any('chl' in k.lower() for k in headers.keys())
                return DetectionResult(
                    is_bot_detected=cf_chl,
                    detection_type=BotDetectionType.CLOUDFLARE,
                    confidence=0.8 if cf_chl else 0.3,
                    reason="Cloudflare headers detected"
                )
        
        # DataDome headers
        if 'x-datadome' in headers_str:
            return DetectionResult(
                is_bot_detected=True,
                detection_type=BotDetectionType.DATADOME,
                confidence=0.95,
                reason="DataDome headers detected"
            )
        
        # Akamai headers
        if 'x-akamai' in headers_str or 'akamai' in headers_str:
            return DetectionResult(
                is_bot_detected=True,
                detection_type=BotDetectionType.AKAMAI,
                confidence=0.7,
                reason="Akamai headers detected"
            )
        
        # PerimeterX headers
        if 'px-' in headers_str or 'perimeterx' in headers_str:
            return DetectionResult(
                is_bot_detected=True,
                detection_type=BotDetectionType.PERIMETERX,
                confidence=0.85,
                reason="PerimeterX headers detected"
            )
        
        # Imperva/Incapsula headers
        if 'x-incap-ses' in headers_str or 'incapsula' in headers_str:
            return DetectionResult(
                is_bot_detected=True,
                detection_type=BotDetectionType.IMPERVA,
                confidence=0.9,
                reason="Imperva/Incapsula headers detected"
            )
        
        return DetectionResult(is_bot_detected=False)
    
    def _check_content(self, content: str) -> DetectionResult:
        """
        كشف أنظمة الحماية من المحتوى.
        
        Args:
            content: محتوى الصفحة.
            
        Returns:
            DetectionResult: نتيجة الكشف.
        """
        if not content:
            return DetectionResult(is_bot_detected=False)
        
        # Cloudflare
        for pattern in self.CLOUDFLARE_PATTERNS:
            if pattern.search(content):
                return DetectionResult(
                    is_bot_detected=True,
                    detection_type=BotDetectionType.CLOUDFLARE,
                    confidence=0.9,
                    reason="Cloudflare challenge page detected"
                )
        
        # DataDome
        for pattern in self.DATADOME_PATTERNS:
            if pattern.search(content):
                return DetectionResult(
                    is_bot_detected=True,
                    detection_type=BotDetectionType.DATADOME,
                    confidence=0.95,
                    reason="DataDome protection detected"
                )
        
        # Akamai
        for pattern in self.AKAMAI_PATTERNS:
            if pattern.search(content):
                return DetectionResult(
                    is_bot_detected=True,
                    detection_type=BotDetectionType.AKAMAI,
                    confidence=0.8,
                    reason="Akamai protection detected"
                )
        
        # PerimeterX
        for pattern in self.PERIMETERX_PATTERNS:
            if pattern.search(content):
                return DetectionResult(
                    is_bot_detected=True,
                    detection_type=BotDetectionType.PERIMETERX,
                    confidence=0.85,
                    reason="PerimeterX protection detected"
                )
        
        # Imperva
        for pattern in self.IMPERVA_PATTERNS:
            if pattern.search(content):
                return DetectionResult(
                    is_bot_detected=True,
                    detection_type=BotDetectionType.IMPERVA,
                    confidence=0.9,
                    reason="Imperva/Incapsula protection detected"
                )
        
        # CAPTCHA
        for pattern in self.CAPTCHA_PATTERNS:
            if pattern.search(content):
                captcha_type = self._identify_captcha_type(content)
                return DetectionResult(
                    is_bot_detected=True,
                    detection_type=captcha_type,
                    confidence=0.85,
                    reason="CAPTCHA detected"
                )
        
        return DetectionResult(is_bot_detected=False)
    
    def _check_blocked_texts(self, content: str) -> DetectionResult:
        """
        البحث عن نصوص تشير إلى الحظر.
        
        Args:
            content: محتوى الصفحة.
            
        Returns:
            DetectionResult: نتيجة الكشف.
        """
        if not content:
            return DetectionResult(is_bot_detected=False)
        
        content_lower = content.lower()
        
        for blocked_text in self.BLOCKED_TEXTS:
            if blocked_text in content_lower:
                return DetectionResult(
                    is_bot_detected=True,
                    detection_type=BotDetectionType.UNKNOWN,
                    confidence=0.7,
                    reason=f"Blocked text detected: '{blocked_text}'"
                )
        
        return DetectionResult(is_bot_detected=False)
    
    def _identify_captcha_type(self, content: str) -> BotDetectionType:
        """
        تحديد نوع CAPTCHA من المحتوى.
        
        Args:
            content: محتوى الصفحة.
            
        Returns:
            BotDetectionType: نوع CAPTCHA.
        """
        content_lower = content.lower()
        
        if 'recaptcha' in content_lower:
            return BotDetectionType.GOOGLE_RECAPTCHA
        elif 'hcaptcha' in content_lower:
            return BotDetectionType.HCAPTCHA
        elif 'funcaptcha' in content_lower or 'arkose' in content_lower:
            return BotDetectionType.FUN_CAPTCHA
        elif 'turnstile' in content_lower:
            return BotDetectionType.CLOUDFLARE
        else:
            return BotDetectionType.UNKNOWN
    
    def get_detection_type_name(self, detection_type: BotDetectionType) -> str:
        """
        الحصول على اسم مقروء لنوع الكشف.
        
        Args:
            detection_type: نوع الكشف.
            
        Returns:
            str: الاسم المقروء.
        """
        names = {
            BotDetectionType.CLOUDFLARE: "Cloudflare",
            BotDetectionType.DATADOME: "DataDome",
            BotDetectionType.AKAMAI: "Akamai",
            BotDetectionType.PERIMETERX: "PerimeterX",
            BotDetectionType.IMPERVA: "Imperva/Incapsula",
            BotDetectionType.GOOGLE_RECAPTCHA: "Google reCAPTCHA",
            BotDetectionType.HCAPTCHA: "hCAPTCHA",
            BotDetectionType.FUN_CAPTCHA: "FunCAPTCHA/Arkose",
            BotDetectionType.UNKNOWN: "Unknown Protection",
        }
        return names.get(detection_type, "Unknown")
