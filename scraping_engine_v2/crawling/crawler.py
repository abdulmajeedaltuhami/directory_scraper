"""
الزاحف التكيفي الرئيسي (Adaptive Crawler).

ينسق بين جميع محركات الكشط ويدير عملية الزحف.
"""

import asyncio
from typing import List, Dict, Any, Optional
from pathlib import Path

from loguru import logger

from core.config import settings
from core.event_bus import EventBus, EventType
from engines.http_engine import HTTPEngine
from engines.browser_engine import BrowserEngine
from anti_bot.detection.detector import AntiBotDetector
from output.exporter import BaseExporter


class AdaptiveCrawler:
    """
    الزاحف التكيفي الرئيسي.
    
    يدير عملية الكشط ويتكيف مع ظروف كل موقع:
    - يستخدم HTTP للصفحات البسيطة
    - يستخدم المتصفح للصفحات الديناميكية
    - يتعامل مع الحماية والبوتات
    """
    
    def __init__(self):
        """تهيئة الزاحف."""
        self._http_engine: Optional[HTTPEngine] = None
        self._browser_engine: Optional[BrowserEngine] = None
        self._detector = AntiBotDetector()
        self._event_bus = EventBus.get_instance()
        self._initialized = False
        self._stats = {
            "total_requests": 0,
            "successful": 0,
            "failed": 0,
            "blocked": 0,
            "cached": 0
        }
    
    async def initialize(self) -> None:
        """تهيئة محركات الكشط."""
        if self._initialized:
            return
        
        logger.info("Initializing AdaptiveCrawler engines...")
        
        # تهيئة محرك HTTP
        self._http_engine = HTTPEngine()
        await self._http_engine.initialize()
        
        # تهيئة محرك المتصفح
        self._browser_engine = BrowserEngine()
        await self._browser_engine.initialize()
        
        self._initialized = True
        logger.success("AdaptiveCrawler engines initialized")
    
    async def crawl(
        self,
        urls: List[str],
        exporter: BaseExporter,
        max_concurrent: int = 5
    ) -> None:
        """
        تنفيذ عملية الكشط.
        
        Args:
            urls: قائمة URLs للكشط.
            exporter: مُصدِّر البيانات.
            max_concurrent: الحد الأقصى للطلبات المتزامنة.
        """
        if not self._initialized:
            raise RuntimeError("Crawler not initialized. Call initialize() first.")
        
        logger.info(f"Starting crawl of {len(urls)} URLs with {max_concurrent} concurrent requests")
        
        semaphore = asyncio.Semaphore(max_concurrent)
        
        async def process_url(url: str) -> Optional[Dict[str, Any]]:
            """معالجة URL واحد."""
            async with semaphore:
                return await self._fetch_and_parse(url)
        
        # إنشاء مهام لجميع URLs
        tasks = [process_url(url) for url in urls]
        
        # تنفيذ المهام
        results = await asyncio.gather(*tasks, return_exceptions=True)
        
        # تصدير النتائج
        exported_count = 0
        for i, result in enumerate(results):
            if isinstance(result, Exception):
                logger.error(f"URL {urls[i]} failed: {result}")
                continue
            
            if result:
                await exporter.export(result)
                exported_count += 1
        
        logger.success(f"Crawling complete. Exported {exported_count}/{len(urls)} items")
        logger.info(f"Stats: {self._stats}")
    
    async def _fetch_and_parse(self, url: str) -> Optional[Dict[str, Any]]:
        """
        جلب وتحليل صفحة واحدة.
        
        Args:
            url: URL الصفحة.
            
        Returns:
            dict | None: البيانات المحللة أو None.
        """
        self._stats["total_requests"] += 1
        
        try:
            # محاولة HTTP أولاً (أسرع)
            response = await self._http_engine.fetch(url)
            
            if response:
                content = response.text
                status_code = response.status_code
                headers = dict(response.headers)
                
                # كشف الحماية
                detection = self._detector.detect(content, status_code, headers)
                
                if detection.is_bot_detected:
                    logger.warning(f"Protection detected at {url}: {detection.reason}")
                    self._stats["blocked"] += 1
                    
                    # الانتقال إلى المتصفح
                    return await self._fetch_with_browser(url)
                
                # تحليل المحتوى
                parsed = await self._parse_content(url, content)
                
                if parsed:
                    self._stats["successful"] += 1
                
                return parsed
        
        except Exception as e:
            logger.error(f"HTTP fetch failed for {url}: {e}")
            # الانتقال إلى المتصفح كبديل
            return await self._fetch_with_browser(url)
        
        return None
    
    async def _fetch_with_browser(self, url: str) -> Optional[Dict[str, Any]]:
        """
        جلب صفحة باستخدام المتصفح.
        
        Args:
            url: URL الصفحة.
            
        Returns:
            dict | None: البيانات المحللة.
        """
        try:
            page_data = await self._browser_engine.navigate(url)
            
            if page_data and page_data.get('content'):
                parsed = await self._parse_content(url, page_data['content'])
                
                if parsed:
                    self._stats["successful"] += 1
                
                return parsed
        
        except Exception as e:
            logger.error(f"Browser fetch failed for {url}: {e}")
            self._stats["failed"] += 1
        
        return None
    
    async def _parse_content(self, url: str, content: str) -> Optional[Dict[str, Any]]:
        """
        تحليل محتوى الصفحة.
        
        Args:
            url: URL الصفحة.
            content: المحتوى.
            
        Returns:
            dict | None: البيانات المحللة.
        """
        # تحليل بسيط افتراضي
        from bs4 import BeautifulSoup
        
        try:
            soup = BeautifulSoup(content, 'html.parser')
            
            data = {
                "url": url,
                "title": soup.title.string if soup.title else "",
                "text": soup.get_text(strip=True)[:1000],  # أول 1000 حرف
                "links": [
                    {"text": a.get_text(strip=True), "href": a.get('href')}
                    for a in soup.find_all('a', href=True)
                ][:20],  # أول 20 رابط
                "timestamp": asyncio.get_event_loop().time()
            }
            
            return data
        
        except Exception as e:
            logger.error(f"Parse failed for {url}: {e}")
            return None
    
    async def close(self) -> None:
        """إغلاق الزاحف وتنظيف الموارد."""
        if not self._initialized:
            return
        
        logger.info("Closing AdaptiveCrawler...")
        
        if self._http_engine:
            await self._http_engine.close()
        
        if self._browser_engine:
            await self._browser_engine.close()
        
        self._initialized = False
        logger.success("AdaptiveCrawler closed")
    
    def get_stats(self) -> Dict[str, int]:
        """
        الحصول على إحصائيات الكشط.
        
        Returns:
            dict: الإحصائيات.
        """
        return self._stats.copy()
