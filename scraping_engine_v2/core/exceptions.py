"""
استثناءات مخصصة لمحرك الكشط التكيفي.

توفر هذه الوحدة تسلسلاً هرمياً شاملاً للاستثناءات يسمح بمعالجة دقيقة للأخطاء
في مختلف طبقات النظام.
"""

from typing import Any, Optional


class ScrapingBaseException(Exception):
    """
    الفئة الأساسية لجميع استثناءات الكشط.
    
    Attributes:
        message: وصف الخطأ.
        details: تفاصيل إضافية عن الخطأ.
        recoverable: ما إذا كان يمكن التعافي من هذا الخطأ.
    """
    
    def __init__(
        self,
        message: str,
        details: Optional[dict[str, Any]] = None,
        recoverable: bool = False
    ) -> None:
        super().__init__(message)
        self.message = message
        self.details = details or {}
        self.recoverable = recoverable
    
    def to_dict(self) -> dict[str, Any]:
        """تحويل الاستثناء إلى قاموس للتسجيل."""
        return {
            "type": self.__class__.__name__,
            "message": self.message,
            "details": self.details,
            "recoverable": self.recoverable
        }


class NetworkError(ScrapingBaseException):
    """
    استثناء لأخطاء الشبكة والاتصال.
    
    يُثار عند فشل طلبات HTTP، أو انتهاء المهلة، أو مشاكل الوكيل.
    """
    
    def __init__(
        self,
        message: str,
        url: Optional[str] = None,
        status_code: Optional[int] = None,
        recoverable: bool = True
    ) -> None:
        details = {"url": url, "status_code": status_code}
        super().__init__(message, details, recoverable)


class AntiBotError(ScrapingBaseException):
    """
    استثناء لكشف أنظمة مكافحة البوتات.
    
    يُثار عند اكتشاف Cloudflare، DataDome، Akamai، أو تحديات CAPTCHA.
    """
    
    def __init__(
        self,
        message: str,
        provider: Optional[str] = None,
        challenge_type: Optional[str] = None,
        recoverable: bool = False
    ) -> None:
        details = {"provider": provider, "challenge_type": challenge_type}
        super().__init__(message, details, recoverable)


class ParsingError(ScrapingBaseException):
    """
    استثناء لأخطاء تحليل المحتوى.
    
    يُثار عند فشل استخراج البيانات أو عندما يكون الهيكل غير متوقع.
    """
    
    def __init__(
        self,
        message: str,
        selector: Optional[str] = None,
        element_type: Optional[str] = None,
        recoverable: bool = False
    ) -> None:
        details = {"selector": selector, "element_type": element_type}
        super().__init__(message, details, recoverable)


class ConfigurationError(ScrapingBaseException):
    """
    استثناء لأخطاء التكوين.
    
    يُثار عند وجود إعدادات غير صالحة أو مفقودة.
    """
    
    def __init__(self, message: str, setting_name: Optional[str] = None) -> None:
        details = {"setting_name": setting_name}
        super().__init__(message, details, recoverable=False)


class DatabaseError(ScrapingBaseException):
    """
    استثناء لأخطاء قاعدة البيانات.
    
    يُثار عند فشل عمليات SQLite أو مشاكل الاتصال.
    """
    
    def __init__(
        self,
        message: str,
        operation: Optional[str] = None,
        recoverable: bool = True
    ) -> None:
        details = {"operation": operation}
        super().__init__(message, details, recoverable)


class PluginError(ScrapingBaseException):
    """
    استثناء لأخطاء الإضافات.
    
    يُثار عند فشل تحميل أو تنفيذ الإضافات.
    """
    
    def __init__(
        self,
        message: str,
        plugin_name: Optional[str] = None,
        recoverable: bool = False
    ) -> None:
        details = {"plugin_name": plugin_name}
        super().__init__(message, details, recoverable)


class CacheError(ScrapingBaseException):
    """
    استثناء لأخطاء الذاكرة المؤقتة.
    
    يُثار عند فشل عمليات التخزين المؤقت أو الاسترجاع.
    """
    
    def __init__(
        self,
        message: str,
        cache_key: Optional[str] = None,
        recoverable: bool = True
    ) -> None:
        details = {"cache_key": cache_key}
        super().__init__(message, details, recoverable)


class RateLimitError(NetworkError):
    """
    استثناء لتجاوز حدود المعدل.
    
    يُثار عند تلقي استجابات 429 Too Many Requests.
    """
    
    def __init__(
        self,
        message: str = "تم تجاوز حد المعدل",
        url: Optional[str] = None,
        retry_after: Optional[int] = None
    ) -> None:
        details = {"url": url, "retry_after": retry_after}
        super().__init__(message, url, 429, recoverable=True)
        self.retry_after = retry_after


class ProxyError(NetworkError):
    """
    استثناء لأخطاء الوكيل.
    
    يُثار عند فشل اتصال الوكيل أو حظره.
    """
    
    def __init__(
        self,
        message: str,
        proxy_address: Optional[str] = None,
        banned: bool = False
    ) -> None:
        details = {"proxy_address": proxy_address, "banned": banned}
        super().__init__(message, recoverable=True)
        self.proxy_address = proxy_address
        self.banned = banned


class CircuitBreakerError(ScrapingBaseException):
    """
    استثناء لقاطع الدائرة المفتوح.
    
    يُثار عندما يكون قاطع الدائرة في حالة Open ويرفض المكالمات.
    """
    
    def __init__(
        self,
        message: str,
        breaker_name: Optional[str] = None,
        recoverable: bool = True
    ) -> None:
        details = {"breaker_name": breaker_name}
        super().__init__(message, details, recoverable)