"""
مستودع selectors لقاعدة البيانات.

يوفر عمليات CRUD لـ selectors المكتشفة مع دعم التخزين والاسترجاع الفعال.
"""

from typing import Optional, Any
from datetime import datetime
import json

from loguru import logger

from memory.memory_engine import get_memory_engine


class SelectorRepository:
    """
    مستودع لإدارة selectors في قاعدة البيانات.
    
    يدعم تخزين واسترجاع وتحديث selectors المستخدمة في استخراج البيانات.
    """
    
    def __init__(self):
        """تهيئة المستودع مع محرك الذاكرة."""
        self._db = get_memory_engine()
        self._table_created = False
    
    async def _ensure_table(self) -> None:
        """ضمان وجود جدول selectors."""
        if self._table_created:
            return
        
        create_table_query = """
        CREATE TABLE IF NOT EXISTS selectors (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            url_pattern TEXT NOT NULL,
            selector_type TEXT NOT NULL,
            selector_value TEXT NOT NULL,
            field_name TEXT NOT NULL,
            confidence_score REAL DEFAULT 0.0,
            success_count INTEGER DEFAULT 0,
            failure_count INTEGER DEFAULT 0,
            last_used_at TIMESTAMP,
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            is_active BOOLEAN DEFAULT 1,
            metadata TEXT
        )
        """
        
        await self._db.execute(create_table_query)
        await self._db.execute("CREATE INDEX IF NOT EXISTS idx_selectors_url ON selectors(url_pattern)")
        await self._db.execute("CREATE INDEX IF NOT EXISTS idx_selectors_field ON selectors(field_name)")
        await self._db.execute("CREATE INDEX IF NOT EXISTS idx_selectors_active ON selectors(is_active)")
        
        self._table_created = True
        logger.debug("Selectors table ensured")
    
    async def create(
        self,
        url_pattern: str,
        selector_type: str,
        selector_value: str,
        field_name: str,
        confidence_score: float = 0.0,
        metadata: Optional[dict] = None
    ) -> int:
        """
        إنشاء selector جديد.
        
        Args:
            url_pattern: نمط URL الذي ينطبق عليه selector.
            selector_type: نوع selector (css, xpath, etc).
            selector_value: قيمة selector.
            field_name: اسم الحقل الذي يستخرجه selector.
            confidence_score: درجة الثقة الأولية.
            metadata: بيانات إضافية بصيغة JSON.
            
        Returns:
            int: معرف الـ selector المنشأ.
        """
        await self._ensure_table()
        
        metadata_json = json.dumps(metadata) if metadata else None
        
        query = """
        INSERT INTO selectors 
        (url_pattern, selector_type, selector_value, field_name, confidence_score, metadata)
        VALUES (?, ?, ?, ?, ?, ?)
        """
        
        params = (url_pattern, selector_type, selector_value, field_name, confidence_score, metadata_json)
        row_id = await self._db.execute(query, params)
        
        logger.debug(f"Created selector {row_id} for field '{field_name}'")
        return row_id or 0
    
    async def get_by_field(
        self,
        field_name: str,
        url_pattern: Optional[str] = None,
        min_confidence: float = 0.0
    ) -> list[dict[str, Any]]:
        """
        جلب selectors لحقل معين.
        
        Args:
            field_name: اسم الحقل المطلوب.
            url_pattern: تصفية حسب نمط URL (اختياري).
            min_confidence: الحد الأدنى لدرجة الثقة.
            
        Returns:
            list[dict]: قائمة selectors المطابقة.
        """
        await self._ensure_table()
        
        query = """
        SELECT * FROM selectors 
        WHERE field_name = ? AND is_active = 1 AND confidence_score >= ?
        """
        params: list[Any] = [field_name, min_confidence]
        
        if url_pattern:
            query += " AND url_pattern LIKE ?"
            params.append(f"%{url_pattern}%")
        
        query += " ORDER BY confidence_score DESC, success_count DESC"
        
        results = await self._db.fetch_all(query, tuple(params))
        
        # تحويل metadata من JSON
        for row in results:
            if row.get("metadata"):
                row["metadata"] = json.loads(row["metadata"])
        
        return results
    
    async def update_success(self, selector_id: int) -> bool:
        """
        تحديث إحصائيات النجاح لـ selector.
        
        Args:
            selector_id: معرف الـ selector.
            
        Returns:
            bool: نجاح العملية.
        """
        await self._ensure_table()
        
        query = """
        UPDATE selectors 
        SET success_count = success_count + 1,
            confidence_score = MIN(1.0, confidence_score + 0.05),
            last_used_at = CURRENT_TIMESTAMP,
            updated_at = CURRENT_TIMESTAMP
        WHERE id = ?
        """
        
        rows_affected = await self._db.execute(query, (selector_id,))
        return rows_affected > 0
    
    async def update_failure(self, selector_id: int) -> bool:
        """
        تحديث إحصائيات الفشل لـ selector.
        
        Args:
            selector_id: معرف الـ selector.
            
        Returns:
            bool: نجاح العملية.
        """
        await self._ensure_table()
        
        query = """
        UPDATE selectors 
        SET failure_count = failure_count + 1,
            confidence_score = MAX(0.0, confidence_score - 0.1),
            last_used_at = CURRENT_TIMESTAMP,
            updated_at = CURRENT_TIMESTAMP
        WHERE id = ?
        """
        
        rows_affected = await self._db.execute(query, (selector_id,))
        
        # تعطيل selector إذا انخفضت ثقته جداً
        if rows_affected > 0:
            await self._db.execute(
                "UPDATE selectors SET is_active = 0 WHERE id = ? AND confidence_score < 0.2",
                (selector_id,)
            )
        
        return rows_affected > 0
    
    async def delete(self, selector_id: int) -> bool:
        """
        حذف selector.
        
        Args:
            selector_id: معرف الـ selector.
            
        Returns:
            bool: نجاح العملية.
        """
        await self._ensure_table()
        
        query = "DELETE FROM selectors WHERE id = ?"
        rows_affected = await self._db.execute(query, (selector_id,))
        
        return rows_affected > 0
    
    async def get_all_active(self, limit: int = 100) -> list[dict[str, Any]]:
        """
        جلب جميع selectors النشطة.
        
        Args:
            limit: الحد الأقصى للنتائج.
            
        Returns:
            list[dict]: قائمة selectors.
        """
        await self._ensure_table()
        
        query = """
        SELECT * FROM selectors 
        WHERE is_active = 1 
        ORDER BY confidence_score DESC, success_count DESC
        LIMIT ?
        """
        
        results = await self._db.fetch_all(query, (limit,))
        
        # تحويل metadata من JSON
        for row in results:
            if row.get("metadata"):
                row["metadata"] = json.loads(row["metadata"])
        
        return results
    
    async def clear_old(self, days: int = 30) -> int:
        """
        حذف selectors القديمة غير المستخدمة.
        
        Args:
            days: عدد الأيام للاحتفاظ بها.
            
        Returns:
            int: عدد الصفوف المحذوفة.
        """
        await self._ensure_table()
        
        query = """
        DELETE FROM selectors 
        WHERE is_active = 0 AND updated_at < datetime('now', '-' || ? || ' days')
        """
        
        rows_deleted = await self._db.execute(query, (days,))
        logger.info(f"Cleared {rows_deleted} old selectors")
        
        return rows_deleted or 0
