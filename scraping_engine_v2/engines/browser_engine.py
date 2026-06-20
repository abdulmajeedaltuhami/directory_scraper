"""
محرك المتصفح غير المتزامن باستخدام Playwright.

يوفر التحكم في المتصفحات للصفحات الديناميكية المعقدة.
"""

import asyncio
from typing import Optional, Dict, Any

from playwright.async_api import async_playwright, Browser, BrowserContext, Page
from loguru import logger

from core.config import settings
from anti_bot.mitigation.stealth import StealthScripts


class BrowserEngine:
    """
    محرك متصفح Playwright غير المتزامن.
    
    يوفر:
    - تشغيل متصفح Headless
    - نصوص التخفي (Stealth)
    - إدارة السياق والصفحات
    - انتظار العناصر الديناميكية
    """
    
    def __init__(self):
        """تهيئة المحرك."""
        self._playwright = None
        self._browser: Optional[Browser] = None
        self._context: Optional[BrowserContext] = None
        self._initialized = False
    
    async def initialize(self) -> None:
        """تهيئة Playwright والمتصفح."""
        if self._initialized:
            return
        
        logger.info("Initializing BrowserEngine...")
        
        # بدء Playwright
        self._playwright = await async_playwright().start()
        
        # إعدادات المتصفح
        browser_args = [
            "--disable-blink-features=AutomationControlled",
            "--disable-dev-shm-usage",
            "--no-sandbox",
            "--disable-setuid-sandbox",
            "--disable-web-security",
            "--disable-features=IsolateOrigins,site-per-process",
        ]
        
        # إطلاق المتصفح
        self._browser = await self._playwright.chromium.launch(
            headless=settings.BROWSER_HEADLESS,
            args=browser_args
        )
        
        # إعداد سياق المتصفح
        context_options = {
            "viewport": {"width": 1920, "height": 1080},
            "user_agent": settings.USER_AGENT,
            "locale": "en-US",
            "timezone_id": "America/New_York",
            "permissions": ["geolocation"],
            "geolocation": {"latitude": 40.7128, "longitude": -74.0060},
        }
        
        self._context = await self._browser.new_context(**context_options)
        
        self._initialized = True
        logger.success("BrowserEngine initialized")
    
    async def navigate(
        self,
        url: str,
        wait_until: str = "networkidle",
        timeout: int = 30000
    ) -> Optional[Dict[str, Any]]:
        """
        التنقل إلى URL.
        
        Args:
            url: URL للتنقل إليه.
            wait_until: حالة الانتظار ("load", "domcontentloaded", "networkidle").
            timeout: مهلة بالمللي ثانية.
            
        Returns:
            dict | None: بيانات الصفحة أو None إذا فشل.
        """
        if not self._initialized:
            raise RuntimeError("BrowserEngine not initialized")
        
        page: Optional[Page] = None
        
        try:
            # إنشاء صفحة جديدة
            page = await self._context.new_page()
            
            # تطبيق نصوص التخفي
            stealth_script = StealthScripts.get_init_script()
            await page.add_init_script(stealth_script)
            
            # التنقل إلى URL
            response = await page.goto(url, wait_until=wait_until, timeout=timeout)
            
            if not response:
                logger.error(f"No response from {url}")
                return None
            
            # انتظار قصير للتأكد من تحميل المحتوى الديناميكي
            await asyncio.sleep(1)
            
            # استخراج بيانات الصفحة
            content = await page.content()
            title = await page.title()
            
            data = {
                "url": url,
                "title": title,
                "content": content,
                "status_code": response.status,
                "headers": response.headers
            }
            
            logger.debug(f"Successfully navigated to {url}")
            return data
        
        except Exception as e:
            logger.error(f"Navigation failed for {url}: {e}")
            return None
        
        finally:
            if page:
                await page.close()
    
    async def screenshot(self, url: str, path: str) -> bool:
        """
        التقاط لقطة شاشة للصفحة.
        
        Args:
            url: URL الصفحة.
            path: مسار حفظ الصورة.
            
        Returns:
            bool: نجاح العملية.
        """
        if not self._initialized:
            return False
        
        page: Optional[Page] = None
        
        try:
            page = await self._context.new_page()
            await page.goto(url, wait_until="networkidle")
            await page.screenshot(path=path, full_page=True)
            logger.debug(f"Screenshot saved to {path}")
            return True
        
        except Exception as e:
            logger.error(f"Screenshot failed: {e}")
            return False
        
        finally:
            if page:
                await page.close()
    
    async def evaluate(self, url: str, script: str) -> Any:
        """
        تنفيذ JavaScript في الصفحة.
        
        Args:
            url: URL الصفحة.
            script: كود JavaScript.
            
        Returns:
            Any: نتيجة التنفيذ.
        """
        if not self._initialized:
            return None
        
        page: Optional[Page] = None
        
        try:
            page = await self._context.new_page()
            await page.goto(url, wait_until="networkidle")
            result = await page.evaluate(script)
            return result
        
        except Exception as e:
            logger.error(f"Evaluate failed: {e}")
            return None
        
        finally:
            if page:
                await page.close()
    
    async def close(self) -> None:
        """إغلاق المتصفح وPlaywright."""
        if not self._initialized:
            return
        
        logger.info("Closing BrowserEngine...")
        
        if self._context:
            await self._context.close()
            self._context = None
        
        if self._browser:
            await self._browser.close()
            self._browser = None
        
        if self._playwright:
            await self._playwright.stop()
            self._playwright = None
        
        self._initialized = False
        logger.success("BrowserEngine closed")
    
    async def __aenter__(self) -> 'BrowserEngine':
        """دعم مدير السياق."""
        await self.initialize()
        return self
    
    async def __aexit__(self, exc_type, exc_val, exc_tb) -> None:
        """إغلاق عند الخروج من السياق."""
        await self.close()
