"""
إعدادات التكوين لمحرك الكشط باستخدام Pydantic Settings.

تحمّل هذه الوحدة جميع متغيرات البيئة وتوفر واجهة موحدة للوصول إليها
مع التحقق من صحتها.
"""

import os
from pathlib import Path
from typing import Any, Optional
from pydantic import Field, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """
    فئة الإعدادات الرئيسية للمحرك.
    
    توفر وصولاً آمناً ومعتمداً لجميع متغيرات البيئة مع قيم افتراضية
    مناسبة للبيئة الإنتاجية.
    
    Attributes:
        max_workers: الحد الأقصى للعاملين المتزامنين.
        request_timeout: مهلة الطلب بالثواني.
        max_retries: الحد الأقصى لعدد المحاولات.
        retry_delay: التأخير بين المحاولات بالثواني.
        proxy_list_path: مسار قائمة البروكسي.
        database_path: مسار قاعدة بيانات SQLite.
        log_level: مستوى التسجيل.
        log_dir: مجلد السجلات.
    """
    
    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        case_sensitive=False,
        extra="ignore"
    )
    
    # إعدادات عامة
    app_name: str = Field(default="ScrapingEngineV2", description="اسم التطبيق")
    debug: bool = Field(default=False, description="تفعيل وضع التصحيح")
    
    # إعدادات الأداء
    max_workers: int = Field(default=10, ge=1, le=100, description="الحد الأقصى للعاملين")
    max_concurrent_browsers: int = Field(default=5, ge=1, le=20, description="الحد الأقصى للمتصفحات")
    max_concurrent_requests: int = Field(default=50, ge=1, le=200, description="الحد الأقصى للطلبات المتزامنة")
    rate_limit_per_domain: int = Field(default=10, ge=1, description="حد المعدل لكل نطاق في الدقيقة")
    request_timeout: float = Field(default=30.0, ge=1.0, description="مهلة الطلب بالثواني")
    connection_timeout: float = Field(default=10.0, ge=1.0, description="مهلة الاتصال بالثواني")
    
    # إعدادات إعادة المحاولة
    max_retries: int = Field(default=3, ge=0, le=10, description="الحد الأقصى للمحاولات")
    retry_delay: float = Field(default=1.0, ge=0.1, description="التأخير الأولي بالثواني")
    retry_backoff: float = Field(default=2.0, ge=1.0, description="مضاعف التأخير")
    
    # إعدادات البروكسي
    proxy_list_path: Optional[Path] = Field(default=None, description="مسار قائمة البروكسي")
    proxy_rotation_enabled: bool = Field(default=True, description="تفعيل تدوير البروكسي")
    proxy_max_failures: int = Field(default=5, ge=1, description="الحد الأقصى لفشل البروكسي")
    
    # إعدادات قاعدة البيانات
    database_path: Path = Field(default=Path("data/engine.db"), description="مسار قاعدة البيانات")
    db_pool_size: int = Field(default=10, ge=1, le=50, description="حجم مجموعة اتصالات DB")
    
    # إعدادات السجلات
    log_level: str = Field(default="INFO", description="مستوى التسجيل")
    log_dir: Path = Field(default=Path("logs"), description="مجلد السجلات")
    log_rotation: str = Field(default="10 MB", description="دوران السجلات")
    log_retention: str = Field(default="7 days", description="الاحتفاظ بالسجلات")
    log_serialization: str = Field(default="JSON", description="تنسيق السجلات")
    
    # إعدادات معدل الطلبات
    rate_limit_enabled: bool = Field(default=True, description="تفعيل حد المعدل")
    rate_limit_requests: int = Field(default=100, ge=1, description="الطلبات في الفترة")
    rate_limit_period: float = Field(default=60.0, ge=1.0, description="الفترة بالثواني")
    
    # إعدادات الذاكرة المؤقتة
    cache_enabled: bool = Field(default=True, description="تفعيل الذاكرة المؤقتة")
    cache_ttl: int = Field(default=300, ge=0, description="وقت صلاحية الذاكرة بالثواني")
    cache_max_size: int = Field(default=1000, ge=1, description="الحد الأقصى للذاكرة")
    
    # إعدادات مكافحة البوتات
    stealth_mode: bool = Field(default=True, description="تفعيل الوضع المخفي")
    block_resources: bool = Field(default=True, description="حجب الموارد غير الضرورية")
    user_agent_rotation: bool = Field(default=True, description="تدوير وكيل المستخدم")
    
    # إعدادات Prometheus للمقاييس
    metrics_enabled: bool = Field(default=False, description="تفعيل المقاييس")
    metrics_port: int = Field(default=9090, ge=1, le=65535, description="منفذ المقاييس")
    
    @field_validator('log_level')
    @classmethod
    def validate_log_level(cls, v: str) -> str:
        """التحقق من صحة مستوى السجل."""
        valid_levels = ["DEBUG", "INFO", "WARNING", "ERROR", "CRITICAL", "TRACE"]
        if v.upper() not in valid_levels:
            raise ValueError(f"مستوى السجل يجب أن يكون أحد: {valid_levels}")
        return v.upper()
    
    @field_validator('database_path', 'log_dir', 'proxy_list_path', mode='before')
    @classmethod
    def resolve_paths(cls, v: Optional[str | Path]) -> Optional[Path]:
        """حل المسارات النسبية إلى مطلقة."""
        if v is None:
            return None
        if isinstance(v, str):
            v = Path(v)
        if not v.is_absolute():
            v = Path(__file__).parent.parent / v
        return v
    
    def create_directories(self) -> None:
        """إنشاء المجلدات المطلوبة إذا لم تكن موجودة."""
        dirs_to_create = [
            self.log_dir,
            self.database_path.parent,
        ]
        
        for directory in dirs_to_create:
            if directory:
                directory.mkdir(parents=True, exist_ok=True)
    
    def get_database_url(self) -> str:
        """الحصول على URL قاعدة البيانات."""
        return f"sqlite+aiosqlite:///{self.database_path}"
    
    def to_dict(self) -> dict[str, Any]:
        """تحويل الإعدادات إلى قاموس."""
        return {
            "app_name": self.app_name,
            "debug": self.debug,
            "max_workers": self.max_workers,
            "max_concurrent_browsers": self.max_concurrent_browsers,
            "request_timeout": self.request_timeout,
            "max_retries": self.max_retries,
            "rate_limit_enabled": self.rate_limit_enabled,
            "cache_enabled": self.cache_enabled,
            "stealth_mode": self.stealth_mode,
        }


# نسخة عامة من الإعدادات
settings = Settings()


def get_settings() -> Settings:
    """
    الحصول على نسخة من الإعدادات.
    
    Returns:
        نسخة من فئة Settings.
    """
    return settings


def reload_settings() -> Settings:
    """
    إعادة تحميل الإعدادات من متغيرات البيئة.
    
    Returns:
        نسخة محدثة من Settings.
    """
    global settings
    settings = Settings()
    return settings