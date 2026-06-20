"""
مستودع هياكل الصفحات لقاعدة البيانات.

يخزن أنماط وهياكل الصفحات للتعرف عليها وتحليلها لاحقاً.
"""

from typing import Optional, Any
import json

from loguru import logger

from memory.memory_engine import get_memory_engine


class StructureRepository:
    """
    مستودع لإدارة هياكل الصفحات في قاعدة البيانات.
    
    يدعم تخزين واسترجاع أنماط DOM والهياكل المكتشفة للصفحات.
    """
    
    def __init__(self):
        """تهيئة المستودع مع محرك الذاكرة."""
        self._db = get_memory_engine()
        self._table_created = False
    
    async def _ensure_table(self) -> None:
        """ضمان وجود جدول structures."""
        if self._table_created:
            return
        
        create_table_query = """
        CREATE TABLE IF NOT EXISTS page_structures (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            url_pattern TEXT NOT NULL,
            domain TEXT NOT NULL,
            structure_hash TEXT NOT NULL,
            dom_signature TEXT NOT NULL,
            tag_distribution TEXT,
            common_selectors TEXT,
            has_pagination BOOLEAN DEFAULT 0,
            has_infinite_scroll BOOLEAN DEFAULT 0,
            detected_framework TEXT,
            confidence_score REAL DEFAULT 0.0,
            sample_count INTEGER DEFAULT 1,
            first_seen_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            last_seen_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            is_active BOOLEAN DEFAULT 1,
            metadata TEXT
        )
        """
        
        await self._db.execute(create_table_query)
        await self._db.execute("CREATE INDEX IF NOT EXISTS idx_structures_domain ON page_structures(domain)")
        await self._db.execute("CREATE INDEX IF NOT EXISTS idx_structures_pattern ON page_structures(url_pattern)")
        await self._db.execute("CREATE INDEX IF NOT EXISTS idx_structures_hash ON page_structures(structure_hash)")
        await self._db.execute("CREATE INDEX IF NOT EXISTS idx_structures_active ON page_structures(is_active)")
        
        self._table_created = True
        logger.debug("Page structures table ensured")
    
    async def store(
        self,
        url_pattern: str,
        domain: str,
        structure_hash: str,
        dom_signature: str,
        tag_distribution: Optional[dict] = None,
        common_selectors: Optional[list[str]] = None,
        has_pagination: bool = False,
        has_infinite_scroll: bool = False,
        detected_framework: Optional[str] = None,
        confidence_score: float = 0.5,
        metadata: Optional[dict] = None
    ) -> int:
        """
        تخزين هيكل صفحة جديد أو تحديث الموجود.
        
        Args:
            url_pattern: نمط URL للصفحة.
            domain: النطاق (domain).
            structure_hash: hash هيكل الصفحة.
            dom_signature: توقيع DOM الفريد.
            tag_distribution: توزيع الوسوم في الصفحة.
            common_selectors: selectors الشائعة.
            has_pagination: هل تحتوي على ترقيم صفحات.
            has_infinite_scroll: هل تحتوي على تمرير لا نهائي.
            detected_framework: الإطار المكتشف (React, Vue, etc).
            confidence_score: درجة الثقة.
            metadata: بيانات إضافية.
            
        Returns:
            int: معرف الهيكل.
        """
        await self._ensure_table()
        
        # التحقق من وجود هيكل مشابه
        existing = await self.get_by_signature(dom_signature)
        
        if existing:
            # تحديث الهيكل الموجود
            update_parts = [
                "sample_count = sample_count + 1",
                "last_seen_at = CURRENT_TIMESTAMP",
                "confidence_score = MIN(1.0, confidence_score + 0.02)"
            ]
            
            params: list[Any] = []
            
            if tag_distribution:
                update_parts.append("tag_distribution = ?")
                params.append(json.dumps(tag_distribution))
            
            if common_selectors:
                update_parts.append("common_selectors = ?")
                params.append(json.dumps(common_selectors))
            
            if detected_framework:
                update_parts.append("detected_framework = ?")
                params.append(detected_framework)
            
            if metadata:
                update_parts.append("metadata = ?")
                params.append(json.dumps(metadata))
            
            params.append(existing["id"])
            
            query = f"""
            UPDATE page_structures 
            SET {', '.join(update_parts)}
            WHERE id = ?
            """
            
            await self._db.execute(query, tuple(params))
            row_id = existing["id"]
            
            logger.debug(f"Updated structure {row_id} with new sample")
            
        else:
            # إنشاء سجل جديد
            metadata_json = json.dumps(metadata) if metadata else None
            tag_dist_json = json.dumps(tag_distribution) if tag_distribution else None
            selectors_json = json.dumps(common_selectors) if common_selectors else None
            
            query = """
            INSERT INTO page_structures 
            (url_pattern, domain, structure_hash, dom_signature, tag_distribution, 
             common_selectors, has_pagination, has_infinite_scroll, detected_framework,
             confidence_score, metadata)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """
            
            params = (
                url_pattern, domain, structure_hash, dom_signature,
                tag_dist_json, selectors_json, has_pagination, has_infinite_scroll,
                detected_framework, confidence_score, metadata_json
            )
            
            row_id = await self._db.execute(query, params)
            logger.debug(f"Created new structure {row_id} for domain {domain}")
        
        return row_id or 0
    
    async def get_by_signature(self, dom_signature: str) -> Optional[dict[str, Any]]:
        """
        جلب هيكل بواسطة توقيع DOM.
        
        Args:
            dom_signature: توقيع DOM للبحث عنه.
            
        Returns:
            dict | None: الهيكل أو None إذا لم يوجد.
        """
        await self._ensure_table()
        
        query = """
        SELECT * FROM page_structures 
        WHERE dom_signature = ? AND is_active = 1
        """
        
        result = await self._db.fetch_one(query, (dom_signature,))
        
        if result:
            if result.get("tag_distribution"):
                result["tag_distribution"] = json.loads(result["tag_distribution"])
            if result.get("common_selectors"):
                result["common_selectors"] = json.loads(result["common_selectors"])
            if result.get("metadata"):
                result["metadata"] = json.loads(result["metadata"])
        
        return result
    
    async def get_by_domain(
        self,
        domain: str,
        limit: int = 10
    ) -> list[dict[str, Any]]:
        """
        جلب الهياكل لنطاق معين.
        
        Args:
            domain: النطاق المطلوب.
            limit: الحد الأقصى للنتائج.
            
        Returns:
            list[dict]: قائمة الهياكل.
        """
        await self._ensure_table()
        
        query = """
        SELECT * FROM page_structures 
        WHERE domain = ? AND is_active = 1
        ORDER BY confidence_score DESC, sample_count DESC
        LIMIT ?
        """
        
        results = await self._db.fetch_all(query, (domain, limit))
        
        for row in results:
            if row.get("tag_distribution"):
                row["tag_distribution"] = json.loads(row["tag_distribution"])
            if row.get("common_selectors"):
                row["common_selectors"] = json.loads(row["common_selectors"])
            if row.get("metadata"):
                row["metadata"] = json.loads(row["metadata"])
        
        return results
    
    async def find_similar(
        self,
        structure_hash: str,
        threshold: float = 0.8
    ) -> list[dict[str, Any]]:
        """
        البحث عن هياكل مشابهة.
        
        Args:
            structure_hash: hash الهيكل للمقارنة.
            threshold: عتبة التشابه.
            
        Returns:
            list[dict]: قائمة الهياكل المشابهة.
        """
        await self._ensure_table()
        
        # بحث بسيط عن هياكل بنفس البادئة (أول 16 حرف)
        prefix = structure_hash[:16]
        
        query = """
        SELECT * FROM page_structures 
        WHERE structure_hash LIKE ? AND is_active = 1
        ORDER BY confidence_score DESC
        LIMIT 10
        """
        
        results = await self._db.fetch_all(query, (f"{prefix}%",))
        
        for row in results:
            if row.get("tag_distribution"):
                row["tag_distribution"] = json.loads(row["tag_distribution"])
            if row.get("common_selectors"):
                row["common_selectors"] = json.loads(row["common_selectors"])
            if row.get("metadata"):
                row["metadata"] = json.loads(row["metadata"])
        
        return results
    
    async def update_confidence(self, structure_id: int, delta: float) -> bool:
        """
        تحديث درجة الثقة لهيكل.
        
        Args:
            structure_id: معرف الهيكل.
            delta: مقدار التغيير (+/-).
            
        Returns:
            bool: نجاح العملية.
        """
        await self._ensure_table()
        
        query = """
        UPDATE page_structures 
        SET confidence_score = MAX(0.0, MIN(1.0, confidence_score + ?)),
            last_seen_at = CURRENT_TIMESTAMP
        WHERE id = ?
        """
        
        rows_affected = await self._db.execute(query, (delta, structure_id))
        
        # تعطيل الهيكل إذا انخفضت ثقته جداً
        if delta < 0:
            await self._db.execute(
                "UPDATE page_structures SET is_active = 0 WHERE id = ? AND confidence_score < 0.2",
                (structure_id,)
            )
        
        return rows_affected > 0
    
    async def get_pagination_patterns(self, domain: str) -> list[dict[str, Any]]:
        """
        جلب أنماط الترقيم لنطاق معين.
        
        Args:
            domain: النطاق المطلوب.
            
        Returns:
            list[dict]: قائمة أنماط الترقيم.
        """
        await self._ensure_table()
        
        query = """
        SELECT * FROM page_structures 
        WHERE domain = ? AND has_pagination = 1 AND is_active = 1
        ORDER BY confidence_score DESC
        """
        
        results = await self._db.fetch_all(query, (domain,))
        
        for row in results:
            if row.get("tag_distribution"):
                row["tag_distribution"] = json.loads(row["tag_distribution"])
            if row.get("common_selectors"):
                row["common_selectors"] = json.loads(row["common_selectors"])
            if row.get("metadata"):
                row["metadata"] = json.loads(row["metadata"])
        
        return results
    
    async def cleanup_inactive(self, days: int = 60) -> int:
        """
        تنظيف الهياكل غير النشطة القديمة.
        
        Args:
            days: عدد الأيام للاحتفاظ بها.
            
        Returns:
            int: عدد الصفوف المحذوفة.
        """
        await self._ensure_table()
        
        query = """
        DELETE FROM page_structures 
        WHERE is_active = 0 AND last_seen_at < datetime('now', '-' || ? || ' days')
        """
        
        rows_deleted = await self._db.execute(query, (days,))
        logger.info(f"Cleaned up {rows_deleted} inactive structures")
        
        return rows_deleted or 0
