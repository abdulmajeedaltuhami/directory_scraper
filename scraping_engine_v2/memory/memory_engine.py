"""
محرك الذاكرة غير المتزامن لإدارة قاعدة بيانات SQLite.

يوفر هذا المحرك مجموعة اتصالات غير متزامنة مع aiosqlite
ويدعم عمليات الإدراج والاستعلام والإغلاق الآمن.
"""

import asyncio
import logging
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Optional, AsyncIterator, Any

import aiosqlite
from loguru import logger

from core.config import settings
from core.decorators import safe_async_execute
from core.event_bus import EventBus, EventType


class MemoryEngine:
    """
    محرك الذاكرة الرئيسي لإدارة اتصالات SQLite غير المتزامنة.
    
    Attributes:
        db_path (Path): مسار ملف قاعدة البيانات.
        pool_size (int): حجم مجموعة الاتصالات.
        _pool (list): قائمة اتصالات aiosqlite المتاحة.
        _lock (asyncio.Lock): قفل للوصول الآمن إلى المجموعة.
    """
    
    def __init__(self, db_path: Optional[Path] = None, pool_size: int = 5):
        """
        تهيئة محرك الذاكرة.
        
        Args:
            db_path: مسار قاعدة البيانات (اختياري، يستخدم الإعدادات الافتراضية إذا لم يُحدد).
            pool_size: عدد الاتصالات في المجموعة.
        """
        self.db_path = db_path or Path(settings.DATABASE_PATH)
        self.pool_size = pool_size
        self._pool: list[aiosqlite.Connection] = []
        self._lock = asyncio.Lock()
        self._initialized = False
        self._event_bus = EventBus.get_instance()
        
        # ضمان وجود مجلد قاعدة البيانات
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
    
    @safe_async_execute(default_return=None)
    async def initialize(self) -> None:
        """
        تهيئة مجموعة اتصالات قاعدة البيانات.
        
        ينشئ هذا الأسلوب اتصالات متعددة ويخزنها في المجموعة
        للاستخدام الفعال عبر العمال المتزامنين.
        """
        if self._initialized:
            logger.warning("MemoryEngine already initialized")
            return
        
        logger.info(f"Initializing MemoryEngine with database: {self.db_path}")
        
        for i in range(self.pool_size):
            try:
                conn = await aiosqlite.connect(
                    str(self.db_path),
                    timeout=settings.DATABASE_TIMEOUT,
                    detect_types=aiosqlite.PARSE_DECLTYPES | aiosqlite.PARSE_COLNAMES
                )
                conn.row_factory = aiosqlite.Row
                
                # تفعيل وضع WAL لأداء أفضل
                await conn.execute("PRAGMA journal_mode=WAL")
                await conn.execute("PRAGMA synchronous=NORMAL")
                await conn.execute("PRAGMA cache_size=10000")
                await conn.execute("PRAGMA temp_store=MEMORY")
                
                self._pool.append(conn)
                logger.debug(f"Connection {i+1}/{self.pool_size} established")
                
            except Exception as e:
                logger.error(f"Failed to create connection {i+1}: {e}")
                await self.close()
                raise
        
        self._initialized = True
        await self._event_bus.emit(EventType.MEMORY_INITIALIZED, {"pool_size": len(self._pool)})
        logger.success(f"MemoryEngine initialized with {len(self._pool)} connections")
    
    @asynccontextmanager
    async def get_connection(self) -> AsyncIterator[aiosqlite.Connection]:
        """
        الحصول على اتصال من المجموعة بشكل آمن.
        
        Yields:
            aiosqlite.Connection: اتصال قاعدة البيانات.
            
        Raises:
            RuntimeError: إذا لم يتم تهيئة المحرك.
        """
        if not self._initialized:
            raise RuntimeError("MemoryEngine not initialized. Call initialize() first.")
        
        conn: Optional[aiosqlite.Connection] = None
        
        while conn is None:
            async with self._lock:
                if self._pool:
                    conn = self._pool.pop()
            
            if conn is None:
                # انتظار بسيط إذا كانت المجموعة فارغة
                await asyncio.sleep(0.01)
        
        try:
            yield conn
        finally:
            async with self._lock:
                self._pool.append(conn)
    
    @safe_async_execute(default_return=0)
    async def execute_many(
        self,
        query: str,
        parameters: list[tuple[Any, ...]]
    ) -> int:
        """
        تنفيذ استعلام مع متعدد القيم بكفاءة.
        
        Args:
            query: استعلام SQL مع placeholders (?).
            parameters: قائمة من tuples تحتوي على القيم.
            
        Returns:
            int: عدد الصفوف المتأثرة.
        """
        rows_affected = 0
        
        async with self.get_connection() as conn:
            cursor = await conn.executemany(query, parameters)
            await conn.commit()
            rows_affected = cursor.rowcount or 0
        
        logger.debug(f"execute_many: {rows_affected} rows affected")
        return rows_affected
    
    @safe_async_execute(default_return=[])
    async def fetch_all(
        self,
        query: str,
        parameters: tuple[Any, ...] = ()
    ) -> list[dict[str, Any]]:
        """
        جلب جميع النتائج من استعلام.
        
        Args:
            query: استعلام SQL.
            parameters: معاملات الاستعلام.
            
        Returns:
            list[dict]: قائمة من القواميس تمثل الصفوف.
        """
        results: list[dict[str, Any]] = []
        
        async with self.get_connection() as conn:
            async with conn.execute(query, parameters) as cursor:
                rows = await cursor.fetchall()
                results = [dict(row) for row in rows]
        
        logger.debug(f"fetch_all: {len(results)} rows returned")
        return results
    
    @safe_async_execute(default_return=None)
    async def fetch_one(
        self,
        query: str,
        parameters: tuple[Any, ...] = ()
    ) -> Optional[dict[str, Any]]:
        """
        جلب صف واحد من استعلام.
        
        Args:
            query: استعلام SQL.
            parameters: معاملات الاستعلام.
            
        Returns:
            dict | None: القاموس الأول أو None إذا لم توجد نتائج.
        """
        async with self.get_connection() as conn:
            async with conn.execute(query, parameters) as cursor:
                row = await cursor.fetchone()
                return dict(row) if row else None
    
    @safe_async_execute(default_return=0)
    async def execute(
        self,
        query: str,
        parameters: tuple[Any, ...] = ()
    ) -> int:
        """
        تنفيذ استعلام وإرجاع عدد الصفوف المتأثرة.
        
        Args:
            query: استعلام SQL.
            parameters: معاملات الاستعلام.
            
        Returns:
            int: عدد الصفوف المتأثرة.
        """
        async with self.get_connection() as conn:
            cursor = await conn.execute(query, parameters)
            await conn.commit()
            return cursor.rowcount or 0
    
    @safe_async_execute(default_return=None)
    async def close(self) -> None:
        """
        إغلاق جميع اتصالات مجموعة الاتصالات بشكل آمن.
        """
        if not self._initialized:
            return
        
        logger.info("Closing MemoryEngine connections...")
        
        for i, conn in enumerate(self._pool):
            try:
                await conn.close()
                logger.debug(f"Connection {i+1} closed")
            except Exception as e:
                logger.error(f"Error closing connection {i+1}: {e}")
        
        self._pool.clear()
        self._initialized = False
        
        await self._event_bus.emit(EventType.MEMORY_CLOSED, {})
        logger.success("MemoryEngine closed successfully")
    
    async def __aenter__(self) -> "MemoryEngine":
        """دعم مدير السياق غير المتزامن."""
        await self.initialize()
        return self
    
    async def __aexit__(self, exc_type, exc_val, exc_tb) -> None:
        """إغلاق المحرك عند الخروج من السياق."""
        await self.close()


# Singleton instance
_memory_engine: Optional[MemoryEngine] = None


def get_memory_engine() -> MemoryEngine:
    """
    الحصول على نسخة Singleton من MemoryEngine.
    
    Returns:
        MemoryEngine: نسخة المحرك المفردة.
    """
    global _memory_engine
    if _memory_engine is None:
        _memory_engine = MemoryEngine()
    return _memory_engine
