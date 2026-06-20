"""
النقطة الرئيسية لدخول محرك الكشط التكيفي.

يجمع هذا الملف جميع مكونات النظام ويبدأ عملية الكشط.
"""

import asyncio
import signal
from pathlib import Path
from typing import Optional, List
import sys

from loguru import logger

from core.config import settings
from core.event_bus import EventBus, EventType
from observability.logger import setup_logging
from memory.memory_engine import get_memory_engine, MemoryEngine
from cache.cache_manager import get_cache_manager, CacheManager
from plugins.registry import PluginRegistry
from crawling.crawler import AdaptiveCrawler
from output.exporter import ExporterFactory


class ScrapingEngine:
    """
    المحرك الرئيسي للكشط.
    
    يدير دورة حياة التطبيق وينسق بين جميع المكونات.
    """
    
    def __init__(self):
        """تهيئة المحرك."""
        self._event_bus: Optional[EventBus] = None
        self._memory_engine: Optional[MemoryEngine] = None
        self._cache_manager: Optional[CacheManager] = None
        self._plugin_registry: Optional[PluginRegistry] = None
        self._crawler: Optional[AdaptiveCrawler] = None
        self._shutdown_event = asyncio.Event()
        self._tasks: List[asyncio.Task] = []
    
    async def initialize(self) -> None:
        """
        تهيئة جميع مكونات النظام.
        
        Raises:
            RuntimeError: إذا فشل تهيئة أي مكون حرج.
        """
        logger.info("=" * 60)
        logger.info("Initializing Adaptive Scraping Engine V2")
        logger.info("=" * 60)
        
        try:
            # 1. إعداد التسجيل
            setup_logging()
            logger.success("Logging system initialized")
            
            # 2. تهيئة ناقل الأحداث
            self._event_bus = EventBus.get_instance()
            await self._event_bus.initialize()
            logger.success("EventBus initialized")
            
            # 3. تهيئة محرك الذاكرة
            self._memory_engine = get_memory_engine()
            await self._memory_engine.initialize()
            logger.success("MemoryEngine initialized")
            
            # 4. تهيئة مدير الذاكرة المؤقتة
            self._cache_manager = get_cache_manager()
            await self._cache_manager.initialize()
            logger.success("CacheManager initialized")
            
            # 5. تهيئة سجل الإضافات
            self._plugin_registry = PluginRegistry.get_instance()
            plugins_dir = Path(__file__).parent / "plugins" / "examples"
            discovered = await self._plugin_registry.discover(plugins_dir)
            await self._plugin_registry.initialize_all()
            logger.success(f"PluginRegistry initialized ({discovered} plugins discovered)")
            
            # 6. تهيئة الزاحف
            self._crawler = AdaptiveCrawler()
            await self._crawler.initialize()
            logger.success("AdaptiveCrawler initialized")
            
            # تسجيل مستمعي الأحداث
            await self._setup_event_listeners()
            
            logger.success("=" * 60)
            logger.success("All components initialized successfully")
            logger.success("=" * 60)
            
        except Exception as e:
            logger.error(f"Failed to initialize engine: {e}")
            await self.shutdown()
            raise
    
    async def _setup_event_listeners(self) -> None:
        """إعداد مستمعي الأحداث العالمية."""
        
        async def on_error(event_data):
            """معالجة الأخطاء العامة."""
            error_type = event_data.get('error_type', 'UNKNOWN')
            message = event_data.get('message', '')
            logger.error(f"Global error event [{error_type}]: {message}")
        
        async def on_proxy_banned(event_data):
            """معالجة حظر البروكسي."""
            proxy = event_data.get('proxy', '')
            logger.warning(f"Proxy banned: {proxy}")
        
        async def on_captcha_detected(event_data):
            """معالجة كشف CAPTCHA."""
            url = event_data.get('url', '')
            captcha_type = event_data.get('captcha_type', 'unknown')
            logger.warning(f"CAPTCHA detected at {url}: {captcha_type}")
        
        # تسجيل المستمعين
        self._event_bus.subscribe(EventType.ERROR_OCCURRED, on_error)
        self._event_bus.subscribe(EventType.PROXY_BANNED, on_proxy_banned)
        self._event_bus.subscribe(EventType.CAPTCHA_DETECTED, on_captcha_detected)
    
    async def run(
        self,
        urls: List[str],
        output_format: str = 'json',
        output_path: Optional[Path] = None
    ) -> None:
        """
        تشغيل عملية الكشط.
        
        Args:
            urls: قائمة URLs للكشط.
            output_format: صيغة الإخراج (json, csv, sqlite).
            output_path: مسار ملف الإخراج.
        """
        if not self._crawler:
            raise RuntimeError("Engine not initialized. Call initialize() first.")
        
        # تحديد مسار الإخراج الافتراضي
        if output_path is None:
            output_dir = Path(settings.OUTPUT_DIR)
            output_dir.mkdir(parents=True, exist_ok=True)
            timestamp = asyncio.get_event_loop().time()
            output_path = output_dir / f"scraped_{int(timestamp)}.{output_format}"
        
        # إنشاء المُصدِّر
        exporter = ExporterFactory.create(output_format, output_path)
        await exporter.initialize()
        
        logger.info(f"Starting crawl of {len(urls)} URLs")
        logger.info(f"Output: {output_path} ({output_format})")
        
        try:
            # بدء الكشط
            await self._crawler.crawl(
                urls=urls,
                exporter=exporter,
                max_concurrent=settings.MAX_CONCURRENT_REQUESTS
            )
            
            logger.success("Crawling completed successfully")
            
        except Exception as e:
            logger.error(f"Crawling failed: {e}")
            raise
        
        finally:
            await exporter.close()
    
    async def shutdown(self) -> None:
        """إيقاف جميع المكونات بشكل آمن."""
        logger.info("Shutting down engine...")
        
        # إلغاء المهام المعلقة
        for task in self._tasks:
            if not task.done():
                task.cancel()
        
        # إيقاف المكونات بالترتيب العكسي
        try:
            if self._crawler:
                await self._crawler.close()
                logger.debug("Crawler stopped")
            
            if self._plugin_registry:
                await self._plugin_registry.shutdown_all()
                logger.debug("Plugins stopped")
            
            if self._cache_manager:
                await self._cache_manager.close()
                logger.debug("CacheManager stopped")
            
            if self._memory_engine:
                await self._memory_engine.close()
                logger.debug("MemoryEngine stopped")
            
            if self._event_bus:
                await self._event_bus.close()
                logger.debug("EventBus stopped")
            
            logger.success("Engine shutdown complete")
            
        except Exception as e:
            logger.error(f"Error during shutdown: {e}")
    
    async def run_with_graceful_shutdown(
        self,
        urls: List[str],
        **kwargs
    ) -> None:
        """
        تشغيل المحرك مع دعم الإيقاف الآمن.
        
        Args:
            urls: قائمة URLs للكشط.
            **kwargs: معاملات إضافية لـ run().
        """
        loop = asyncio.get_event_loop()
        
        # إعداد إشارات الإيقاف
        def signal_handler(sig):
            logger.info(f"Received signal {sig}, initiating graceful shutdown...")
            self._shutdown_event.set()
        
        for sig in (signal.SIGTERM, signal.SIGINT):
            try:
                loop.add_signal_handler(sig, lambda s=sig: signal_handler(s))
            except NotImplementedError:
                # Windows لا يدعم إشارات معينة
                pass
        
        try:
            await self.initialize()
            await self.run(urls, **kwargs)
        except asyncio.CancelledError:
            logger.info("Operation cancelled")
        finally:
            await self.shutdown()


async def main():
    """الدالة الرئيسية للتشغيل."""
    # مثال على الاستخدام
    urls = [
        "https://example.com/page1",
        "https://example.com/page2",
        "https://example.com/page3",
    ]
    
    engine = ScrapingEngine()
    
    try:
        await engine.run_with_graceful_shutdown(
            urls=urls,
            output_format='json',
        )
    except Exception as e:
        logger.error(f"Engine failed: {e}")
        sys.exit(1)


if __name__ == "__main__":
    asyncio.run(main())
