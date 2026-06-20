"""
نظام الأحداث غير المتزامن (Event Bus) لمحرك الكشط.

يوفر هذا النظام نمط النشر/الاشتراك (Pub/Sub) للتواصل بين المكونات
بدون اقتران مباشر، مما يسمح ببنية مرنة وقابلة للتوسع.
"""

import asyncio
from collections import defaultdict
from dataclasses import dataclass, field
from datetime import datetime
from enum import Enum
from typing import Any, Callable, Coroutine, Optional
from loguru import logger


class EventType(Enum):
    """أنواع الأحداث المتاحة في النظام."""
    
    # أحداث الطلب
    REQUEST_START = "request_start"
    REQUEST_SUCCESS = "request_success"
    REQUEST_FAILED = "request_failed"
    
    # أحداث البروكسي
    PROXY_ADDED = "proxy_added"
    PROXY_REMOVED = "proxy_removed"
    PROXY_BANNED = "proxy_banned"
    PROXY_FAILED = "proxy_failed"
    PROXY_ROTATED = "proxy_rotated"
    PROXY_SUCCESS = "proxy_success"
    PROXY_DEAD = "proxy_dead"
    
    # أحداث مكافحة البوتات
    CAPTCHA_DETECTED = "captcha_detected"
    ANTIBOT_CHALLENGE = "antibot_challenge"
    
    # أحداث التحليل
    SELECTOR_CHANGED = "selector_changed"
    PARSING_COMPLETE = "parsing_complete"
    PARSING_FAILED = "parsing_failed"
    
    # أحداث الاكتشاف
    API_DISCOVERED = "api_discovered"
    STRUCTURE_LEARNED = "structure_learned"
    
    # أحداث المرونة
    CIRCUIT_STATE_CHANGED = "circuit_state_changed"
    RETRY_SUCCESS = "retry_success"
    RETRY_FAILED = "retry_failed"
    RATE_LIMIT_ADJUSTED = "rate_limit_adjusted"
    REQUEST_FINGERPRINTED = "request_fingerprinted"
    
    # أحداث عامة
    ERROR_OCCURRED = "error_occurred"
    METRICS_UPDATE = "metrics_update"
    SHUTDOWN_REQUESTED = "shutdown_requested"


@dataclass
class Event:
    """
    تمثيل حدث في النظام.
    
    Attributes:
        event_type: نوع الحدث من EventType.
        payload: بيانات الحدث.
        timestamp: وقت حدوث الحدث.
        source: المكون الذي أصدر الحدث.
    """
    
    event_type: EventType
    payload: dict[str, Any] = field(default_factory=dict)
    timestamp: datetime = field(default_factory=datetime.utcnow)
    source: Optional[str] = None
    
    def to_dict(self) -> dict[str, Any]:
        """تحويل الحدث إلى قاموس للتسجيل."""
        return {
            "event_type": self.event_type.value,
            "payload": self.payload,
            "timestamp": self.timestamp.isoformat(),
            "source": self.source
        }


class EventBus:
    """
    نظام إدارة الأحداث غير المتزامن.
    
    يوفر آلية للنشر والاشتراك للأحداث تسمح للمكونات بالتواصل
    بدون معرفة مباشرة ببعضها البعض.
    
    Example:
        ```python
        bus = EventBus()
        
        async def handler(event):
            print(f\"Received: {event.event_type}\")
        
        await bus.subscribe(EventType.REQUEST_SUCCESS, handler)
        await bus.publish(Event.REQUEST_SUCCESS, {"url": "..."})
        ```
    """
    
    _instance: Optional["EventBus"] = None
    _lock = asyncio.Lock()
    
    def __new__(cls) -> "EventBus":
        """تنفيذ نمط Singleton لضمان وجود نسخة واحدة فقط."""
        if cls._instance is None:
            cls._instance = super().__new__(cls)
            cls._instance._initialized = False
        return cls._instance
    
    def __init__(self) -> None:
        """تهيئة ناقل الأحداث."""
        if self._initialized:
            return
        
        self._subscribers: dict[EventType, list[Callable[[Event], Coroutine]]] = defaultdict(list)
        self._queue: asyncio.Queue[Event] = asyncio.Queue()
        self._running = False
        self._worker_task: Optional[asyncio.Task] = None
        self._initialized = True
        
        logger.info("تم تهيئة EventBus بنجاح")
    
    @classmethod
    def get_instance(cls) -> "EventBus":
        """الحصول على نسخة من EventBus."""
        if cls._instance is None:
            # إنشاء نسخة متزامنة للاستخدام الأولي
            cls._instance = cls()
        return cls._instance
    
    @classmethod
    async def get_instance_async(cls) -> "EventBus":
        """الحصول على نسخة من EventBus بشكل غير متزامن مع قفل."""
        async with cls._lock:
            if cls._instance is None:
                cls._instance = cls()
            return cls._instance
    
    async def start(self) -> None:
        """بدء معالجة الأحداث في الخلفية."""
        if self._running:
            return
        
        self._running = True
        self._worker_task = asyncio.create_task(self._process_events())
        logger.info("بدأت معالجة الأحداث")
    
    async def stop(self) -> None:
        """إيقاف معالجة الأحداث وتنظيف الموارد."""
        self._running = False
        
        # نشر حدث الإيقاف
        await self.publish(Event(
            event_type=EventType.SHUTDOWN_REQUESTED,
            payload={"reason": "system_shutdown"}
        ))
        
        # انتظار معالجة جميع الأحداث المتبقية
        if self._worker_task:
            try:
                await asyncio.wait_for(self._worker_task, timeout=5.0)
            except asyncio.TimeoutError:
                self._worker_task.cancel()
        
        logger.info("تم إيقاف EventBus")
    
    async def subscribe(
        self,
        event_type: EventType,
        handler: Callable[[Event], Coroutine]
    ) -> None:
        """
        الاشتراك في نوع حدث معين.
        
        Args:
            event_type: نوع الحدث للاشتراك فيه.
            handler: دالة غير متزامنة للتعامل مع الحدث.
        """
        async with self._lock:
            self._subscribers[event_type].append(handler)
            logger.debug(f"اشترك معالج جديد في {event_type.value}")
    
    async def unsubscribe(
        self,
        event_type: EventType,
        handler: Callable[[Event], Coroutine]
    ) -> None:
        """
        إلغاء الاشتراك من نوع حدث معين.
        
        Args:
            event_type: نوع الحدث لإلغاء الاشتراك منه.
            handler: المعالج المراد إزالته.
        """
        async with self._lock:
            if handler in self._subscribers[event_type]:
                self._subscribers[event_type].remove(handler)
                logger.debug(f"أُلغي اشتراك معالج من {event_type.value}")
    
    async def publish(self, event_type_or_event: EventType | Event, payload: dict[str, Any] = None) -> None:
        """
        نشر حدث في النظام.
        
        Args:
            event_type_or_event: نوع الحدث من EventType أو كائن Event.
            payload: بيانات الحدث (يستخدم فقط إذا كان الأول هو EventType).
        """
        if isinstance(event_type_or_event, Event):
            event = event_type_or_event
        else:
            event = Event(event_type=event_type_or_event, payload=payload or {})
        
        await self._queue.put(event)
        logger.trace(f"نُشر حدث: {event.event_type.value}")
    
    async def publish_direct(self, event: Event) -> None:
        """
        نشر حدث مباشرة دون استخدام الطابور (للأحداث الحرجة).
        
        Args:
            event: الحدث المراد نشره.
        """
        await self._dispatch_event(event)
    
    async def _process_events(self) -> None:
        """معالجة الأحداث من الطابور."""
        while self._running:
            try:
                event = await asyncio.wait_for(self._queue.get(), timeout=1.0)
                await self._dispatch_event(event)
                self._queue.task_done()
            except asyncio.TimeoutError:
                continue
            except Exception as e:
                logger.error(f"خطأ في معالجة الحدث: {e}")
    
    async def _dispatch_event(self, event: Event) -> None:
        """
        إرسال الحدث إلى جميع المعالجين المشتركين.
        
        Args:
            event: الحدث المراد إرساله.
        """
        handlers = self._subscribers.get(event.event_type, [])
        
        if not handlers:
            logger.trace(f"لا يوجد معالجون للحدث: {event.event_type.value}")
            return
        
        # تنفيذ جميع المعالجين بشكل متزامن
        tasks = [handler(event) for handler in handlers]
        results = await asyncio.gather(*tasks, return_exceptions=True)
        
        # تسجيل أي أخطاء في المعالجين
        for i, result in enumerate(results):
            if isinstance(result, Exception):
                logger.error(
                    f"خطأ في معالج الحدث {event.event_type.value}: {result}"
                )
    
    def get_subscriber_count(self, event_type: EventType) -> int:
        """
        الحصول على عدد المعالجين المشتركين لنوع حدث معين.
        
        Args:
            event_type: نوع الحدث.
            
        Returns:
            عدد المعالجين المشتركين.
        """
        return len(self._subscribers.get(event_type, []))
    
    async def wait_for_event(
        self,
        event_type: EventType,
        timeout: Optional[float] = None
    ) -> Event:
        """
        الانتظار حتى يحدث حدث معين.
        
        Args:
            event_type: نوع الحدث المطلوب.
            timeout: الحد الأقصى للانتظار بالثواني.
            
        Returns:
            الحدث الذي تم استقباله.
            
        Raises:
            asyncio.TimeoutError: إذا انتهت المهلة.
        """
        start_time = asyncio.get_event_loop().time()
        
        while True:
            # التحقق من الطابور
            while not self._queue.empty():
                event = self._queue.get_nowait()
                if event.event_type == event_type:
                    return event
                # إعادة الحدث للطابور إذا لم يكن مطابقاً
                await self._queue.put(event)
            
            # التحقق من المهلة
            if timeout and (asyncio.get_event_loop().time() - start_time) > timeout:
                raise asyncio.TimeoutError(
                    f"انتهت مهلة الانتظار للحدث {event_type.value}"
                )
            
            await asyncio.sleep(0.1)