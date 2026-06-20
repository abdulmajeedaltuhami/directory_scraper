"""
محرك HTTP غير المتزامن.

يستخدم httpx لإجراء طلبات HTTP سريعة وفعالة.
"""

import asyncio
from typing import Optional, Dict, Any
from dataclasses import dataclass

import httpx
from loguru import logger

from core.config import settings


@dataclass
class HTTPResponse:
    """استجابة HTTP مبسطة."""
    status_code: int
    headers: Dict[str, str]
    text: str
    url: str


class HTTPEngine:
    """
    محرك HTTP غير المتزامن.
    
    يوفر:
    - طلبات HTTP/HTTP2
    - دعم البروكسي
    - إعادة المحاولة التلقائية
    - تحديد المعدل
    """
    
    def __init__(self):
        """تهيئة المحرك."""
        self._client: Optional[httpx.AsyncClient] = None
        self._initialized = False
    
    async def initialize(self) -> None:
        """تهيئة عميل HTTP."""
        if self._initialized:
            return
        
        # إعدادات العميل
        limits = httpx.Limits(
            max_connections=settings.MAX_CONCURRENT_REQUESTS,
            max_keepalive_connections=20
        )
        
        timeout = httpx.Timeout(
            timeout=settings.REQUEST_TIMEOUT,
            connect=10.0
        )
        
        # ترويسات افتراضية
        headers = {
            "User-Agent": settings.USER_AGENT,
            "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
            "Accept-Language": "en-US,en;q=0.9",
            "Accept-Encoding": "gzip, deflate, br",
            "Connection": "keep-alive",
            "Upgrade-Insecure-Requests": "1",
        }
        
        self._client = httpx.AsyncClient(
            headers=headers,
            timeout=timeout,
            limits=limits,
            follow_redirects=True,
            http2=True
        )
        
        self._initialized = True
        logger.debug("HTTPEngine initialized")
    
    async def fetch(
        self,
        url: str,
        method: str = "GET",
        headers: Optional[Dict[str, str]] = None,
        data: Optional[Dict[str, Any]] = None,
        retries: int = 3
    ) -> Optional[HTTPResponse]:
        """
        جلب URL باستخدام HTTP.
        
        Args:
            url: URL للطلب.
            method: طريقة HTTP.
            headers: ترويسات إضافية.
            data: بيانات الطلب (لـ POST).
            retries: عدد مرات إعادة المحاولة.
            
        Returns:
            HTTPResponse | None: الاستجابة أو None إذا فشلت جميع المحاولات.
        """
        if not self._initialized:
            raise RuntimeError("HTTPEngine not initialized")
        
        for attempt in range(retries):
            try:
                response = await self._client.request(
                    method=method,
                    url=url,
                    headers=headers,
                    data=data
                )
                
                return HTTPResponse(
                    status_code=response.status_code,
                    headers=dict(response.headers),
                    text=response.text,
                    url=str(response.url)
                )
                
            except httpx.TimeoutException as e:
                logger.warning(f"Timeout on attempt {attempt + 1} for {url}: {e}")
            
            except httpx.HTTPError as e:
                logger.warning(f"HTTP error on attempt {attempt + 1} for {url}: {e}")
            
            except Exception as e:
                logger.error(f"Unexpected error on attempt {attempt + 1} for {url}: {e}")
            
            if attempt < retries - 1:
                # انتظار تصاعدي قبل إعادة المحاولة
                wait_time = min(2 ** attempt, 10)
                await asyncio.sleep(wait_time)
        
        logger.error(f"All {retries} attempts failed for {url}")
        return None
    
    async def get(self, url: str, **kwargs) -> Optional[HTTPResponse]:
        """طلب GET."""
        return await self.fetch(url, method="GET", **kwargs)
    
    async def post(
        self,
        url: str,
        data: Optional[Dict[str, Any]] = None,
        **kwargs
    ) -> Optional[HTTPResponse]:
        """طلب POST."""
        return await self.fetch(url, method="POST", data=data, **kwargs)
    
    async def close(self) -> None:
        """إغلاق العميل."""
        if self._client:
            await self._client.aclose()
            self._client = None
        
        self._initialized = False
        logger.debug("HTTPEngine closed")
    
    async def __aenter__(self) -> 'HTTPEngine':
        """دعم مدير السياق."""
        await self.initialize()
        return self
    
    async def __aexit__(self, exc_type, exc_val, exc_tb) -> None:
        """إغلاق عند الخروج من السياق."""
        await self.close()
