"""
سجل الإضافات (Plugin Registry).

يوفر نظام تسجيل تلقائي للإضافات مع دعم الاكتشاف الديناميكي.
"""

import importlib
import inspect
from pathlib import Path
from typing import Dict, List, Type, Optional, Any
from dataclasses import dataclass, field

from loguru import logger

from plugins.base_plugin import BasePlugin


@dataclass
class PluginInfo:
    """
    معلومات عن إضافة مسجلة.
    
    Attributes:
        name: اسم الإضافة.
        class_type: نوع الفئة.
        instance: النسخة المنشأة.
        priority: أولوية التنفيذ.
        enabled: هل الإضافة مفعلة.
        path: مسار الملف.
    """
    name: str
    class_type: Type[BasePlugin]
    instance: Optional[BasePlugin] = None
    priority: int = 0
    enabled: bool = True
    path: str = ""


class PluginRegistry:
    """
    سجل مركزي للإضافات.
    
    يدعم:
    - التسجيل اليدوي
    - الاكتشاف التلقائي من مجلد
    - التنفيذ حسب الأولوية
    - التفعيل/التعطيل الديناميكي
    """
    
    _instance: Optional['PluginRegistry'] = None
    
    def __new__(cls) -> 'PluginRegistry':
        """تنفيذ Singleton."""
        if cls._instance is None:
            cls._instance = super().__new__(cls)
            cls._instance._initialized = False
        return cls._instance
    
    def __init__(self):
        if self._initialized:
            return
        
        self._plugins: Dict[str, PluginInfo] = {}
        self._plugin_order: List[str] = []
        self._initialized = True
        logger.debug("PluginRegistry initialized")
    
    @classmethod
    def get_instance(cls) -> 'PluginRegistry':
        """
        الحصول على نسخة السجل المفردة.
        
        Returns:
            PluginRegistry: نسخة السجل.
        """
        return cls()
    
    def register(
        self,
        plugin_class: Type[BasePlugin],
        override: bool = False
    ) -> bool:
        """
        تسجيل إضافة يدوياً.
        
        Args:
            plugin_class: فئة الإضافة.
            override: هل يجب تجاوز إضافة موجودة بنفس الاسم.
            
        Returns:
            bool: نجاح التسجيل.
        """
        if not inspect.isclass(plugin_class) or not issubclass(plugin_class, BasePlugin):
            logger.error(f"Invalid plugin class: {plugin_class}")
            return False
        
        # إنشاء نسخة مؤقتة للحصول على المعلومات
        try:
            temp_instance = plugin_class()
            name = temp_instance.name
            priority = temp_instance.priority
            enabled = temp_instance.enabled
        except Exception as e:
            logger.error(f"Failed to instantiate plugin {plugin_class}: {e}")
            # استخدام القيم الافتراضية
            name = plugin_class.__name__
            priority = getattr(plugin_class, 'priority', 0)
            enabled = getattr(plugin_class, 'enabled', True)
        
        if name in self._plugins and not override:
            logger.warning(f"Plugin '{name}' already registered. Use override=True to replace.")
            return False
        
        plugin_info = PluginInfo(
            name=name,
            class_type=plugin_class,
            priority=priority,
            enabled=enabled,
            path=inspect.getfile(plugin_class) if hasattr(plugin_class, '__module__') else ""
        )
        
        self._plugins[name] = plugin_info
        
        # الحفاظ على الترتيب حسب الأولوية
        self._plugin_order.append(name)
        self._plugin_order.sort(
            key=lambda n: self._plugins[n].priority,
            reverse=True
        )
        
        logger.info(f"Registered plugin: {name} (priority={priority})")
        return True
    
    def unregister(self, name: str) -> bool:
        """
        إزالة إضافة من السجل.
        
        Args:
            name: اسم الإضافة.
            
        Returns:
            bool: نجاح الإزالة.
        """
        if name not in self._plugins:
            logger.warning(f"Plugin '{name}' not found")
            return False
        
        plugin_info = self._plugins[name]
        
        # استدعاء shutdown إذا كانت الإضافة مهيأة
        if plugin_info.instance:
            try:
                import asyncio
                asyncio.create_task(plugin_info.instance.shutdown())
            except Exception as e:
                logger.error(f"Error shutting down plugin {name}: {e}")
        
        del self._plugins[name]
        self._plugin_order.remove(name)
        
        logger.info(f"Unregistered plugin: {name}")
        return True
    
    async def discover(self, plugins_dir: Path) -> int:
        """
        اكتشاف الإضافات تلقائياً من مجلد.
        
        Args:
            plugins_dir: مجلد الإضافات.
            
        Returns:
            int: عدد الإضافات المكتشفة.
        """
        if not plugins_dir.exists():
            logger.warning(f"Plugins directory does not exist: {plugins_dir}")
            return 0
        
        count = 0
        
        # البحث عن ملفات Python في المجلد
        for py_file in plugins_dir.glob("*.py"):
            if py_file.name.startswith("_"):
                continue
            
            module_name = f"plugins.{py_file.stem}"
            
            try:
                module = importlib.import_module(module_name)
                
                # البحث عن فئات ترث من BasePlugin
                for name, obj in inspect.getmembers(module, inspect.isclass):
                    if issubclass(obj, BasePlugin) and obj != BasePlugin:
                        if self.register(obj, override=False):
                            count += 1
                
            except Exception as e:
                logger.error(f"Failed to load plugin from {py_file}: {e}")
        
        logger.info(f"Discovered {count} new plugins from {plugins_dir}")
        return count
    
    async def initialize_all(self) -> None:
        """تهيئة جميع الإضافات المفعلة."""
        for name in self._plugin_order:
            plugin_info = self._plugins[name]
            
            if not plugin_info.enabled:
                continue
            
            try:
                instance = plugin_info.class_type()
                await instance.initialize()
                plugin_info.instance = instance
                logger.debug(f"Initialized plugin: {name}")
            except Exception as e:
                logger.error(f"Failed to initialize plugin {name}: {e}")
    
    async def shutdown_all(self) -> None:
        """إيقاف جميع الإضافات."""
        for name in reversed(self._plugin_order):
            plugin_info = self._plugins[name]
            
            if plugin_info.instance:
                try:
                    await plugin_info.instance.shutdown()
                except Exception as e:
                    logger.error(f"Failed to shutdown plugin {name}: {e}")
    
    def enable(self, name: str) -> bool:
        """تفعيل إضافة."""
        if name not in self._plugins:
            return False
        
        self._plugins[name].enabled = True
        logger.info(f"Enabled plugin: {name}")
        return True
    
    def disable(self, name: str) -> bool:
        """تعطيل إضافة."""
        if name not in self._plugins:
            return False
        
        self._plugins[name].enabled = False
        logger.info(f"Disabled plugin: {name}")
        return True
    
    def get(self, name: str) -> Optional[BasePlugin]:
        """
        الحصول على نسخة من إضافة.
        
        Args:
            name: اسم الإضافة.
            
        Returns:
            BasePlugin | None: نسخة الإضافة أو None.
        """
        if name not in self._plugins:
            return None
        
        plugin_info = self._plugins[name]
        
        if plugin_info.instance is None:
            try:
                plugin_info.instance = plugin_info.class_type()
            except Exception as e:
                logger.error(f"Failed to create plugin instance {name}: {e}")
                return None
        
        return plugin_info.instance
    
    def get_all_enabled(self) -> List[BasePlugin]:
        """
        الحصول على جميع الإضافات المفعلة مرتبة حسب الأولوية.
        
        Returns:
            List[BasePlugin]: قائمة الإضافات.
        """
        enabled_plugins = []
        
        for name in self._plugin_order:
            plugin_info = self._plugins[name]
            
            if plugin_info.enabled:
                if plugin_info.instance is None:
                    try:
                        plugin_info.instance = plugin_info.class_type()
                    except Exception as e:
                        logger.error(f"Failed to create plugin instance {name}: {e}")
                        continue
                
                enabled_plugins.append(plugin_info.instance)
        
        return enabled_plugins
    
    def list_plugins(self) -> List[Dict[str, Any]]:
        """
        الحصول على قائمة بجميع الإضافات المسجلة.
        
        Returns:
            List[Dict]: معلومات الإضافات.
        """
        return [
            {
                "name": info.name,
                "version": getattr(info.class_type, 'version', '1.0.0'),
                "description": getattr(info.class_type, 'description', ''),
                "priority": info.priority,
                "enabled": info.enabled,
                "path": info.path
            }
            for info in self._plugins.values()
        ]
    
    def __len__(self) -> int:
        """عدد الإضافات المسجلة."""
        return len(self._plugins)
    
    def __contains__(self, name: str) -> bool:
        """التحقق من وجود إضافة."""
        return name in self._plugins
    
    def __iter__(self):
        """تكرار عبر أسماء الإضافات."""
        return iter(self._plugin_order)


# دالة مساعدة لتسجيل الإضافة عبر decorator
def register_plugin(cls: Type[BasePlugin]) -> Type[BasePlugin]:
    """
    decorator لتسجيل إضافة تلقائياً.
    
    Usage:
        @register_plugin
        class MyPlugin(BasePlugin):
            ...
    """
    registry = PluginRegistry.get_instance()
    registry.register(cls)
    return cls
