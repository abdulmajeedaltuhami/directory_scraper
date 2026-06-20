"""
مُصدِّر البيانات (Exporter).

يوفر كتابة غير متزامنة للبيانات بصيغ متعددة:
- JSON
- CSV
- SQLite
"""

import asyncio
import csv
import json
from abc import ABC, abstractmethod
from pathlib import Path
from typing import Any, Dict, List, Optional
from datetime import datetime

import aiosqlite
from loguru import logger

from core.config import settings


class BaseExporter(ABC):
    """
    الفئة الأساسية لمُصدِّري البيانات.
    
    توفر واجهة موحدة لتصدير البيانات.
    """
    
    def __init__(self, output_path: Path):
        """
        تهيئة المُصدِّر.
        
        Args:
            output_path: مسار ملف الإخراج.
        """
        self.output_path = output_path
        self._initialized = False
    
    @abstractmethod
    async def initialize(self) -> None:
        """تهيئة المُصدِّر."""
        pass
    
    @abstractmethod
    async def export(self, data: Dict[str, Any]) -> None:
        """
        تصدير سجل بيانات واحد.
        
        Args:
            data: البيانات للتصدير.
        """
        pass
    
    @abstractmethod
    async def export_many(self, data_list: List[Dict[str, Any]]) -> None:
        """
        تصدير قائمة من السجلات.
        
        Args:
            data_list: قائمة البيانات.
        """
        pass
    
    @abstractmethod
    async def close(self) -> None:
        """إغلاق المُصدِّر وتنظيف الموارد."""
        pass
    
    async def __aenter__(self) -> 'BaseExporter':
        """دعم مدير السياق."""
        await self.initialize()
        return self
    
    async def __aexit__(self, exc_type, exc_val, exc_tb) -> None:
        """إغلاق عند الخروج من السياق."""
        await self.close()


class JSONExporter(BaseExporter):
    """
    مُصدِّر JSON غير متزامن.
    
    يكتب البيانات كسطور JSON (JSON Lines) أو كمصفوفة.
    """
    
    def __init__(
        self,
        output_path: Path,
        as_array: bool = False,
        pretty: bool = False
    ):
        """
        تهيئة مُصدِّر JSON.
        
        Args:
            output_path: مسار ملف الإخراج.
            as_array: هل يجب الكتابة كمصفوفة JSON.
            pretty: هل يجب تنسيق الإخراج.
        """
        super().__init__(output_path)
        self.as_array = as_array
        self.pretty = pretty
        self._file = None
        self._data_list: List[Dict[str, Any]] = []
        self._lock = asyncio.Lock()
    
    async def initialize(self) -> None:
        """تهيئة ملف JSON."""
        if self._initialized:
            return
        
        # ضمان وجود المجلد
        self.output_path.parent.mkdir(parents=True, exist_ok=True)
        
        if self.as_array:
            # جمع كل البيانات في قائمة
            self._data_list = []
        else:
            # وضع JSON Lines - إنشاء الملف
            self._file = open(self.output_path, 'w', encoding='utf-8')
        
        self._initialized = True
        logger.info(f"JSONExporter initialized: {self.output_path}")
    
    async def export(self, data: Dict[str, Any]) -> None:
        """تصدير سجل واحد."""
        async with self._lock:
            if self.as_array:
                self._data_list.append(data)
            else:
                if self._file:
                    line = json.dumps(data, ensure_ascii=False, default=str)
                    self._file.write(line + '\n')
    
    async def export_many(self, data_list: List[Dict[str, Any]]) -> None:
        """تصدير قائمة سجلات."""
        for data in data_list:
            await self.export(data)
    
    async def close(self) -> None:
        """إغلاق الملف وكتابة البيانات النهائية."""
        if not self._initialized:
            return
        
        async with self._lock:
            if self.as_array:
                # كتابة المصفوفة كاملة
                indent = 2 if self.pretty else None
                with open(self.output_path, 'w', encoding='utf-8') as f:
                    json.dump(self._data_list, f, ensure_ascii=False, indent=indent, default=str)
            else:
                if self._file:
                    self._file.flush()
                    self._file.close()
                    self._file = None
        
        self._initialized = False
        logger.info(f"JSONExporter closed: {self.output_path}")


class CSVExporter(BaseExporter):
    """
    مُصدِّر CSV غير متزامن.
    
    يكتب البيانات كملف CSV مع رؤوس أعمدة تلقائية.
    """
    
    def __init__(
        self,
        output_path: Path,
        delimiter: str = ',',
        encoding: str = 'utf-8-sig'
    ):
        """
        تهيئة مُصدِّر CSV.
        
        Args:
            output_path: مسار ملف الإخراج.
            delimiter: محدد الأعمدة.
            encoding: ترميز الملف.
        """
        super().__init__(output_path)
        self.delimiter = delimiter
        self.encoding = encoding
        self._file = None
        self._writer = None
        self._fieldnames: Optional[List[str]] = None
        self._lock = asyncio.Lock()
    
    async def initialize(self) -> None:
        """تهيئة ملف CSV."""
        if self._initialized:
            return
        
        # ضمان وجود المجلد
        self.output_path.parent.mkdir(parents=True, exist_ok=True)
        
        self._file = open(
            self.output_path,
            'w',
            encoding=self.encoding,
            newline=''
        )
        
        self._initialized = True
        logger.info(f"CSVExporter initialized: {self.output_path}")
    
    async def export(self, data: Dict[str, Any]) -> None:
        """تصدير سجل واحد."""
        async with self._lock:
            if not self._file:
                return
            
            # تحديد أسماء الأعمدة من أول سجل
            if self._fieldnames is None:
                self._fieldnames = list(data.keys())
                self._writer = csv.DictWriter(
                    self._file,
                    fieldnames=self._fieldnames,
                    delimiter=self.delimiter,
                    extrasaction='ignore'
                )
                self._writer.writeheader()
            
            # تنظيف البيانات
            cleaned_data = {k: self._clean_value(v) for k, v in data.items()}
            self._writer.writerow(cleaned_data)
    
    async def export_many(self, data_list: List[Dict[str, Any]]) -> None:
        """تصدير قائمة سجلات."""
        for data in data_list:
            await self.export(data)
    
    def _clean_value(self, value: Any) -> str:
        """تنظيف قيمة للكتابة في CSV."""
        if value is None:
            return ''
        if isinstance(value, (list, dict)):
            return json.dumps(value, ensure_ascii=False, default=str)
        if isinstance(value, datetime):
            return value.isoformat()
        return str(value)
    
    async def close(self) -> None:
        """إغلاق الملف."""
        if not self._initialized:
            return
        
        async with self._lock:
            if self._file:
                self._file.flush()
                self._file.close()
                self._file = None
                self._writer = None
        
        self._initialized = False
        logger.info(f"CSVExporter closed: {self.output_path}")


class SQLiteExporter(BaseExporter):
    """
    مُصدِّر SQLite غير متزامن.
    
    يكتب البيانات في جدول SQLite.
    """
    
    def __init__(
        self,
        output_path: Path,
        table_name: str = 'scraped_data',
        batch_size: int = 100
    ):
        """
        تهيئة مُصدِّر SQLite.
        
        Args:
            output_path: مسار ملف قاعدة البيانات.
            table_name: اسم الجدول.
            batch_size: حجم الدفعة للكتابة المجمعة.
        """
        super().__init__(output_path)
        self.table_name = table_name
        self.batch_size = batch_size
        self._conn: Optional[aiosqlite.Connection] = None
        self._lock = asyncio.Lock()
        self._batch: List[Dict[str, Any]] = []
    
    async def initialize(self) -> None:
        """تهيئة اتصال قاعدة البيانات والجدول."""
        if self._initialized:
            return
        
        # ضمان وجود المجلد
        self.output_path.parent.mkdir(parents=True, exist_ok=True)
        
        self._conn = await aiosqlite.connect(str(self.output_path))
        await self._conn.execute("PRAGMA journal_mode=WAL")
        await self._conn.execute("PRAGMA synchronous=NORMAL")
        
        self._initialized = True
        logger.info(f"SQLiteExporter initialized: {self.output_path}")
    
    async def _ensure_table(self, columns: List[str]) -> None:
        """ضمان وجود الجدول بالأعمدة المطلوبة."""
        if not self._conn:
            return
        
        # إنشاء أعمدة ديناميكية بناءً على البيانات
        column_defs = [
            "id INTEGER PRIMARY KEY AUTOINCREMENT",
            "created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP"
        ]
        
        for col in columns:
            safe_col = col.replace('-', '_').replace(' ', '_')
            column_defs.append(f"{safe_col} TEXT")
        
        create_sql = f"""
        CREATE TABLE IF NOT EXISTS {self.table_name} (
            {', '.join(column_defs)}
        )
        """
        
        await self._conn.execute(create_sql)
        await self._conn.commit()
    
    async def export(self, data: Dict[str, Any]) -> None:
        """تصدير سجل واحد."""
        async with self._lock:
            self._batch.append(data)
            
            if len(self._batch) >= self.batch_size:
                await self._flush_batch()
    
    async def export_many(self, data_list: List[Dict[str, Any]]) -> None:
        """تصدير قائمة سجلات."""
        async with self._lock:
            self._batch.extend(data_list)
            
            while len(self._batch) >= self.batch_size:
                await self._flush_batch()
    
    async def _flush_batch(self) -> None:
        """تفريغ الدفعة إلى قاعدة البيانات."""
        if not self._batch or not self._conn:
            return
        
        # تحديد الأعمدة من جميع السجلات
        all_columns = set()
        for record in self._batch:
            all_columns.update(record.keys())
        
        columns = sorted(all_columns)
        
        # ضمان وجود الجدول
        await self._ensure_table(columns)
        
        # تحضير القيم
        safe_columns = [col.replace('-', '_').replace(' ', '_') for col in columns]
        placeholders = ', '.join(['?' for _ in columns])
        insert_sql = f"""
        INSERT INTO {self.table_name} ({', '.join(safe_columns)})
        VALUES ({placeholders})
        """
        
        # تنفيذ الدفعات
        for record in self._batch:
            values = [
                json.dumps(record.get(col), default=str) if isinstance(record.get(col), (list, dict)) else str(record.get(col) or '')
                for col in columns
            ]
            await self._conn.execute(insert_sql, tuple(values))
        
        await self._conn.commit()
        logger.debug(f"Flushed {len(self._batch)} records to SQLite")
        self._batch.clear()
    
    async def close(self) -> None:
        """إغلاق الاتصال وتفريغ أي بيانات متبقية."""
        if not self._initialized:
            return
        
        async with self._lock:
            # تفريغ الدفعة الأخيرة
            if self._batch:
                await self._flush_batch()
            
            if self._conn:
                await self._conn.close()
                self._conn = None
        
        self._initialized = False
        logger.info(f"SQLiteExporter closed: {self.output_path}")


class ExporterFactory:
    """
    مصنع لإنشاء المُصدِّرات.
    
    يوفر طريقة بسيطة لإنشاء المُصدِّر المناسب بناءً على الصيغة.
    """
    
    @staticmethod
    def create(
        format: str,
        output_path: Path,
        **kwargs
    ) -> BaseExporter:
        """
        إنشاء مُصدِّر بناءً على الصيغة.
        
        Args:
            format: صيغة الإخراج ('json', 'csv', 'sqlite').
            output_path: مسار الإخراج.
            **kwargs: معاملات إضافية للمُصدِّر.
            
        Returns:
            BaseExporter: المُصدِّر المنشأ.
            
        Raises:
            ValueError: إذا كانت الصيغة غير مدعومة.
        """
        format = format.lower()
        
        exporters = {
            'json': JSONExporter,
            'csv': CSVExporter,
            'sqlite': SQLiteExporter,
        }
        
        if format not in exporters:
            raise ValueError(f"Unsupported format: {format}. Supported: {list(exporters.keys())}")
        
        return exporters[format](output_path, **kwargs)
    
    @staticmethod
    def from_extension(output_path: Path, **kwargs) -> BaseExporter:
        """
        إنشاء مُصدِّر بناءً على امتداد الملف.
        
        Args:
            output_path: مسار الإخراج.
            **kwargs: معاملات إضافية.
            
        Returns:
            BaseExporter: المُصدِّر المنشأ.
        """
        ext = output_path.suffix.lower()
        
        ext_map = {
            '.json': 'json',
            '.csv': 'csv',
            '.db': 'sqlite',
            '.sqlite': 'sqlite',
        }
        
        format = ext_map.get(ext, 'json')
        return ExporterFactory.create(format, output_path, **kwargs)
