"""
الواجهة الأساسية للإضافات (Plugins).

تحدد هذه الفئة المجردة hooks التي يمكن للإضافات تنفيذها
للتدخل في دورة حياة عملية الكشط.
"""

from abc import ABC, abstractmethod
from typing import Any, Optional, Dict
from dataclasses import dataclass, field


@dataclass
class PluginContext:
    """
    سياق تنفيذ الإضافة.
    
    Attributes:
        url: URL الحالي.
        domain: النطاق.
        response_data: بيانات الاستجابة.
        parsed_data: البيانات المحللة.
        metadata: بيانات إضافية.
    """
    url: str
    domain: str
    response_data: Optional[Dict[str, Any]] = None
    parsed_data: Optional[Dict[str, Any]] = None
    metadata: Dict[str, Any] = field(default_factory=dict)


class BasePlugin(ABC):
    """
    الفئة الأساسية لجميع الإضافات.
    
    توفر hooks للتدخل في:
    - قبل الطلب (pre_request)
    - بعد الاستجابة (post_response)
    - بعد التحليل (post_parse)
    - تحويل البيانات (transform_data)
    - عند الخطأ (on_error)
    """
    
    # معلومات الإضافة
    name: str = "base_plugin"
    version: str = "1.0.0"
    description: str = "Base plugin interface"
    enabled: bool = True
    
    # أولوية التنفيذ (الأعلى يُنفذ أولاً)
    priority: int = 0
    
    def __init__(self):
        """تهيئة الإضافة."""
        self._context: Optional[PluginContext] = None
    
    @property
    def context(self) -> Optional[PluginContext]:
        """الحصول على السياق الحالي."""
        return self._context
    
    async def initialize(self) -> None:
        """
        تهيئة الإضافة عند التحميل.
        
        يمكن تنفيذه لإعداد الموارد المطلوبة.
        """
        pass
    
    async def shutdown(self) -> None:
        """
        إيقاف الإضافة عند الإغلاق.
        
        يمكن تنفيذه لتنظيف الموارد.
        """
        pass
    
    async def pre_request(self, context: PluginContext) -> Optional[Dict[str, Any]]:
        """
        يُنفذ قبل إرسال الطلب.
        
        يمكن استخدامه لـ:
        - تعديل الترويسات
        - إضافة cookies
        - تغيير User-Agent
        
        Args:
            context: سياق الطلب.
            
        Returns:
            Dict | None: ترويسات أو إعدادات معدلة (اختياري).
        """
        self._context = context
        return None
    
    async def post_response(
        self,
        context: PluginContext,
        status_code: int,
        headers: Dict[str, str],
        content: str
    ) -> Optional[Dict[str, Any]]:
        """
        يُنفذ بعد استلام الاستجابة.
        
        يمكن استخدامه لـ:
        - التحقق من صحة الاستجابة
        - استخراج cookies
        - كشف الحماية
        
        Args:
            context: سياق الطلب.
            status_code: كود الحالة HTTP.
            headers: ترويسات الاستجابة.
            content: محتوى الاستجابة.
            
        Returns:
            Dict | None: بيانات معدلة للاستجابة (اختياري).
        """
        self._context = context
        return None
    
    async def post_parse(
        self,
        context: PluginContext,
        parsed_data: Dict[str, Any]
    ) -> Optional[Dict[str, Any]]:
        """
        يُنفذ بعد تحليل الصفحة.
        
        يمكن استخدامه لـ:
        - تنظيف البيانات
        - استخراج حقول إضافية
        - التحقق من اكتمال البيانات
        
        Args:
            context: سياق الطلب.
            parsed_data: البيانات المحللة.
            
        Returns:
            Dict | None: بيانات معدلة (اختياري).
        """
        self._context = context
        return None
    
    async def transform_data(
        self,
        context: PluginContext,
        data: Dict[str, Any]
    ) -> Optional[Dict[str, Any]]:
        """
        يُنفذ لتحويل البيانات النهائية قبل التصدير.
        
        يمكن استخدامه لـ:
        - تغيير أسماء الحقول
        - تنسيق القيم
        - إضافة حقول محسوبة
        
        Args:
            context: سياق الطلب.
            data: البيانات النهائية.
            
        Returns:
            Dict | None: بيانات محولة (اختياري).
        """
        self._context = context
        return None
    
    async def on_error(
        self,
        context: PluginContext,
        error: Exception,
        error_type: str
    ) -> Optional[bool]:
        """
        يُنفذ عند حدوث خطأ.
        
        يمكن استخدامه لـ:
        - تسجيل الأخطاء المخصصة
        - اتخاذ إجراءات تعويضية
        - تحديد ما إذا كان يجب إعادة المحاولة
        
        Args:
            context: سياق الطلب.
            error: الاستثناء الذي حدث.
            error_type: نوع الخطأ.
            
        Returns:
            bool | None: True لإعادة المحاولة، False للتوقف، None للسلوك الافتراضي.
        """
        self._context = context
        return None
    
    async def on_pagination(
        self,
        context: PluginContext,
        page_number: int,
        next_url: Optional[str]
    ) -> Optional[str]:
        """
        يُنفذ عند التعامل مع الترقيم.
        
        يمكن استخدامه لـ:
        - توليد URLs下一页
        - تعديل منطق الترقيم
        
        Args:
            context: سياق الطلب.
            page_number: رقم الصفحة الحالية.
            next_url: URL الصفحة التالية (إذا وُجد).
            
        Returns:
            str | None: URL مخصص للصفحة التالية (اختياري).
        """
        self._context = context
        return None
    
    def __repr__(self) -> str:
        """تمثيل نصي للإضافة."""
        return f"{self.__class__.__name__}(name={self.name}, version={self.version}, enabled={self.enabled})"
    
    def __str__(self) -> str:
        """وصف الإضافة."""
        return f"{self.name} v{self.version} - {self.description}"
