"""
مستودع البصمات (Fingerprints) لقاعدة البيانات.

يخزن بصمات الطلبات والصفحات لتتبع التغيرات وتجنب التكرار.
"""

from typing import Optional, Any
import hashlib
import json

from loguru import logger

from memory.memory_engine import get_memory_engine


class FingerprintRepository:
    """
    مستودع لإدارة بصمات URLs والمحتوى في قاعدة البيانات.
    
    يدعم تخزين واسترجاع البصمات لتحديد الصفحات الفريدة وتتبع التغيرات.
    """
    
    def __init__(self):
        """تهيئة المستودع مع محرك الذاكرة."""
        self._db = get_memory_engine()
        self._table_created = False
    
    async def _ensure_table(self) -> None:
        """ضمان وجود جدول fingerprints."""
        if self._table_created:
            return
        
        create_table_query = """
        CREATE TABLE IF NOT EXISTS fingerprints (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            url TEXT NOT NULL UNIQUE,
            content_hash TEXT NOT NULL,
            request_hash TEXT NOT NULL,
            page_structure_hash TEXT,
            selector_set_hash TEXT,
            first_seen_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            last_seen_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            visit_count INTEGER DEFAULT 1,
            content_changed BOOLEAN DEFAULT 0,
            metadata TEXT
        )
        """
        
        await self._db.execute(create_table_query)
        await self._db.execute("CREATE INDEX IF NOT EXISTS idx_fingerprints_url ON fingerprints(url)")
        await self._db.execute("CREATE INDEX IF NOT EXISTS idx_fingerprints_content ON fingerprints(content_hash)")
        await self._db.execute("CREATE INDEX IF NOT EXISTS idx_fingerprints_request ON fingerprints(request_hash)")
        
        self._table_created = True
        logger.debug("Fingerprints table ensured")
    
    @staticmethod
    def generate_content_hash(content: str) -> str:
        """
        توليد hash للمحتوى.
        
        Args:
            content: المحتوى المراد تجزئته.
            
        Returns:
            str: SHA256 hash.
        """
        return hashlib.sha256(content.encode('utf-8')).hexdigest()
    
    @staticmethod
    def generate_request_hash(url: str, method: str = "GET", body: Optional[str] = None) -> str:
        """
        توليد hash للطلب.
        
        Args:
            url: URL الطلب.
            method: طريقة HTTP.
            body: جسم الطلب (اختياري).
            
        Returns:
            str: SHA256 hash.
        """
        data = f"{method}:{url}:{body or ''}"
        return hashlib.sha256(data.encode('utf-8')).hexdigest()
    
    async def upsert(
        self,
        url: str,
        content_hash: str,
        request_hash: str,
        page_structure_hash: Optional[str] = None,
        selector_set_hash: Optional[str] = None,
        metadata: Optional[dict] = None
    ) -> tuple[int, bool]:
        """
        إدخال أو تحديث بصمة.
        
        Args:
            url: URL الصفحة.
            content_hash: hash المحتوى.
            request_hash: hash الطلب.
            page_structure_hash: hash هيكل الصفحة (اختياري).
            selector_set_hash: hash مجموعة selectors (اختياري).
            metadata: بيانات إضافية.
            
        Returns:
            tuple[int, bool]: (المعرف، هل تغير المحتوى).
        """
        await self._ensure_table()
        
        # التحقق من وجود البصمة
        existing = await self.get_by_url(url)
        
        content_changed = False
        
        if existing:
            # التحقق من تغير المحتوى
            content_changed = existing["content_hash"] != content_hash
            
            # تحديث السجل الموجود
            update_parts = [
                "content_hash = ?",
                "request_hash = ?",
                "last_seen_at = CURRENT_TIMESTAMP",
                "visit_count = visit_count + 1",
                "content_changed = ?"
            ]
            
            params: list[Any] = [content_hash, request_hash, content_changed]
            
            if page_structure_hash:
                update_parts.append("page_structure_hash = ?")
                params.append(page_structure_hash)
            
            if selector_set_hash:
                update_parts.append("selector_set_hash = ?")
                params.append(selector_set_hash)
            
            if metadata:
                update_parts.append("metadata = ?")
                params.append(json.dumps(metadata))
            
            params.append(existing["id"])
            
            query = f"""
            UPDATE fingerprints 
            SET {', '.join(update_parts)}
            WHERE id = ?
            """
            
            await self._db.execute(query, tuple(params))
            row_id = existing["id"]
            
            logger.debug(f"Updated fingerprint {row_id}, content_changed={content_changed}")
            
        else:
            # إنشاء سجل جديد
            metadata_json = json.dumps(metadata) if metadata else None
            
            query = """
            INSERT INTO fingerprints 
            (url, content_hash, request_hash, page_structure_hash, selector_set_hash, metadata)
            VALUES (?, ?, ?, ?, ?, ?)
            """
            
            params = (url, content_hash, request_hash, page_structure_hash, selector_set_hash, metadata_json)
            row_id = await self._db.execute(query, params)
            
            logger.debug(f"Created new fingerprint {row_id} for {url}")
        
        return row_id or 0, content_changed
    
    async def get_by_url(self, url: str) -> Optional[dict[str, Any]]:
        """
        جلب بصمة بواسطة URL.
        
        Args:
            url: URL الصفحة.
            
        Returns:
            dict | None: البصمة أو None إذا لم توجد.
        """
        await self._ensure_table()
        
        query = "SELECT * FROM fingerprints WHERE url = ?"
        result = await self._db.fetch_one(query, (url,))
        
        if result and result.get("metadata"):
            result["metadata"] = json.loads(result["metadata"])
        
        return result
    
    async def get_by_request_hash(self, request_hash: str) -> Optional[dict[str, Any]]:
        """
        جلب بصمة بواسطة request hash.
        
        Args:
            request_hash: hash الطلب.
            
        Returns:
            dict | None: البصمة أو None إذا لم توجد.
        """
        await self._ensure_table()
        
        query = "SELECT * FROM fingerprints WHERE request_hash = ?"
        result = await self._db.fetch_one(query, (request_hash,))
        
        if result and result.get("metadata"):
            result["metadata"] = json.loads(result["metadata"])
        
        return result
    
    async def has_visited(self, url: str) -> bool:
        """
        التحقق مما إذا تمت زيارة URL من قبل.
        
        Args:
            url: URL للتحقق.
            
        Returns:
            bool: True إذا تمت الزيارة.
        """
        result = await self.get_by_url(url)
        return result is not None
    
    async def mark_as_changed(self, url: str) -> bool:
        """
        تعليم صفحة بأن محتواها قد تغير.
        
        Args:
            url: URL الصفحة.
            
        Returns:
            bool: نجاح العملية.
        """
        await self._ensure_table()
        
        query = """
        UPDATE fingerprints 
        SET content_changed = 1 
        WHERE url = ?
        """
        
        rows_affected = await self._db.execute(query, (url,))
        return rows_affected > 0
    
    async def get_recent_changes(self, limit: int = 100) -> list[dict[str, Any]]:
        """
        جلب الصفحات التي تغير محتواها مؤخراً.
        
        Args:
            limit: الحد الأقصى للنتائج.
            
        Returns:
            list[dict]: قائمة الصفحات المتغيرة.
        """
        await self._ensure_table()
        
        query = """
        SELECT * FROM fingerprints 
        WHERE content_changed = 1 
        ORDER BY last_seen_at DESC 
        LIMIT ?
        """
        
        results = await self._db.fetch_all(query, (limit,))
        
        for row in results:
            if row.get("metadata"):
                row["metadata"] = json.loads(row["metadata"])
        
        return results
    
    async def cleanup_old(self, days: int = 90) -> int:
        """
        تنظيف البصمات القديمة.
        
        Args:
            days: عدد الأيام للاحتفاظ بها.
            
        Returns:
            int: عدد الصفوف المحذوفة.
        """
        await self._ensure_table()
        
        query = """
        DELETE FROM fingerprints 
        WHERE last_seen_at < datetime('now', '-' || ? || ' days') AND content_changed = 0
        """
        
        rows_deleted = await self._db.execute(query, (days,))
        logger.info(f"Cleaned up {rows_deleted} old fingerprints")
        
        return rows_deleted or 0
