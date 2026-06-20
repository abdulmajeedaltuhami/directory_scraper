"""
إعداد نظام التسجيل باستخدام Loguru.

يوفر هذا النظام تسجيلًا منظمًا متعدد الملفات مع دعم JSON
ودوران السجلات والاحتفاظ بها.
"""

import sys
from pathlib import Path
from loguru import logger

# إضافة المسار الأساسي إلى sys.path للوصول إلى core
sys.path.insert(0, str(Path(__file__).parent.parent))

from core.config import settings


def setup_logging() -> None:
    """
    تهيئة نظام التسجيل المتعدد الملفات.
    
    يُعدّل هذا الدالة Logger لإخراج السجلات إلى:
    - logs/runtime.log: جميع السجلات العامة
    - logs/errors.log: أخطاء فقط (ERROR فما فوق)
    - logs/network.log: سجلات الشبكة والاتصالات
    
    يتم تنسيق السجلات بصيغة JSON لتسهيل التحليل.
    """
    
    # إزالة المعالج الافتراضي
    logger.remove()
    
    # إنشاء مجلد السجلات إذا لم يكن موجوداً
    settings.log_dir.mkdir(parents=True, exist_ok=True)
    
    # تنسيق السجلات العادي للتطوير
    console_format = (
        "<green>{time:YYYY-MM-DD HH:mm:ss.SSS}</green> | "
        "<level>{level: <8}</level> | "
        "<cyan>{name}</cyan>:<cyan>{function}</cyan>:<cyan>{line}</cyan> | "
        "<level>{message}</level>"
    )
    
    # تنسيق JSON للإنتاج
    json_format = (
        "{time:ISO8601} | {level} | {name}:{function}:{line} | "
        "{message} | {extra}"
    )
    
    # إضافة معالج وحدة التحكم (Console Handler)
    logger.add(
        sys.stderr,
        format=console_format,
        level=settings.log_level if not settings.debug else "DEBUG",
        colorize=True,
        enqueue=True  # استخدام طابور آمن للخيط
    )
    
    # إضافة معالج السجلات العامة
    logger.add(
        settings.log_dir / "runtime.log",
        format=json_format,
        level=settings.log_level,
        rotation=settings.log_rotation,
        retention=settings.log_retention,
        compression="zip",
        serialize=True,  # تنسيق JSON
        enqueue=True,
        backtrace=True,
        diagnose=settings.debug
    )
    
    # إضافة معالج سجلات الأخطاء
    logger.add(
        settings.log_dir / "errors.log",
        format=json_format,
        level="ERROR",
        rotation=settings.log_rotation,
        retention=settings.log_retention,
        compression="zip",
        serialize=True,
        enqueue=True,
        backtrace=True,
        diagnose=settings.debug
    )
    
    # إضافة معالج سجلات الشبكة
    logger.add(
        settings.log_dir / "network.log",
        format=json_format,
        level="DEBUG",
        rotation=settings.log_rotation,
        retention=settings.log_retention,
        compression="zip",
        serialize=True,
        enqueue=True,
        filter=lambda record: "network" in record["extra"].get("category", "")
    )
    
    # إضافة معالج سجلات التحليل
    logger.add(
        settings.log_dir / "parsing.log",
        format=json_format,
        level="DEBUG",
        rotation=settings.log_rotation,
        retention=settings.log_retention,
        compression="zip",
        serialize=True,
        enqueue=True,
        filter=lambda record: "parsing" in record["extra"].get("category", "")
    )
    
    logger.info("تم تهيئة نظام التسجيل بنجاح")
    logger.debug(f"مجلد السجلات: {settings.log_dir}")
    logger.debug(f"مستوى التسجيل: {settings.log_level}")


def get_logger(name: str = __name__) -> logger:
    """
    الحصول على نسخة مسماة من المسجل.
    
    Args:
        name: اسم المسجل (عادةً __name__).
    
    Returns:
        نسخة من logger مهيأة للاستخدام.
    
    Example:
        ```python
        log = get_logger(__name__)
        log.info(\"رسالة سجل\")
        ```
    """
    return logger.bind(name=name)


def log_context(context: dict[str, str]) -> None:
    """
    إضافة سياق للسجلات اللاحقة.
    
    Args:
        context: قاموس يحتوي على معلومات السياق.
    
    Example:
        ```python
        log_context({\"url\": \"example.com\", \"worker_id\": \"1\"})
        logger.info(\"حدث شيء ما\")
        ```
    """
    logger.bind(**context)


def patch_logger_for_category(category: str) -> None:
    """
    إضافة فئة مخصصة للسجلات.
    
    Args:
        category: الفئة المراد إضافتها (مثل 'network', 'parsing').
    """
    def add_category(record: dict) -> bool:
        record["extra"]["category"] = category
        return True
    
    logger.patch(add_category)


__all__ = ["setup_logging", "get_logger", "log_context"]