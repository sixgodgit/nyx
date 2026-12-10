"""Bounded task state owned by an authenticated in-process host."""
from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass, replace
from threading import Lock
import time
from uuid import uuid4

from nexsandglass.core import memid, provenance, store_context
from nexsandglass.core.store_context import StoreContext, StoreScopeError
from nexsandglass.runtime.contracts import ContextPacket, EvidenceRef, RecallRequest, _identifier, packet_for
from nexsandglass.runtime.host_context import source_reference


@dataclass(frozen=True)
class WorkingTask:
    task_id: str
    version: str
    scene_id: str | None
    scene_version: int
    focus_id: str | None
    pending_ids: tuple[str, ...]


class WorkingMemory:
    """One active task for the lifetime of a host session and store binding.

    State contains canonical IDs, never copied facts or transcript text. A
    host can resume an earlier task by activating it again with its inputs.
    Every activation creates a fresh version, including resumption after restart.
    """

    MAX_PENDING = 16
    MAX_SENT = 32
    MAX_FOCUS_CHARS = 1000

    def __init__(self, store: StoreContext, session_id: str):
        if not isinstance(store, StoreContext):
            raise TypeError("store must be a StoreContext")
        _identifier("session_id", session_id)
        self._store = store
        self._session_id = session_id
        self._lock = Lock()
        self._task: WorkingTask | None = None
        self._sent: tuple[str, ...] = ()
        self._closed = False

    def activate(self, task_id: str, *, scene_id: str | None = None, scene_version: int = 0,
                 focus_id: str | None = None, pending_ids: Sequence[str] = ()) -> WorkingTask:
        """Replace the active task or scene with host-confirmed state."""
        _identifier("task_id", task_id)
        _identifier("scene_id", scene_id, optional=True)
        _identifier("focus_id", focus_id, optional=True)
        if type(scene_version) is not int or not 0 <= scene_version <= 2**31 - 1:
            raise ValueError("scene_version must be a nonnegative 32-bit integer")
        if isinstance(pending_ids, (str, bytes)) or not isinstance(pending_ids, Sequence):
            raise TypeError("pending_ids must be a sequence of canonical IDs")
        if len(pending_ids) > self.MAX_PENDING:
            raise ValueError("too many pending items")
        pending = tuple(pending_ids)
        for mid in pending:
            _identifier("pending_id", mid)
        task = WorkingTask(task_id, uuid4().hex, scene_id, scene_version,
                           focus_id, tuple(dict.fromkeys(pending)))
        self._check_store()
        with self._lock:
            if self._closed:
                raise RuntimeError("working session has ended")
            self._task = task
            self._sent = ()
        return task

    def finish_task(self, version: str) -> bool:
        """Retire the matching task without letting a delayed finish end another."""
        self._check_store()
        with self._lock:
            if self._task is None or self._task.version != version:
                return False
            self._task = None
            self._sent = ()
            return True

    def close(self) -> None:
        self._check_store()
        with self._lock:
            self._task = None
            self._sent = ()
            self._closed = True

    def pending_evidence(self, version: str) -> tuple[EvidenceRef, ...]:
        """Resolve unfinished-item references through current source policy."""
        self._check_store()
        with self._lock:
            task = self._task
        if task is None or task.version != version:
            return ()
        with self._store.bind():
            refs = tuple(ref for mid in task.pending_ids if (ref := source_reference(mid, "working_task")))
        with self._lock:
            return refs if self._task is task else ()

    def focus_record(self, version: str) -> tuple[str, str, EvidenceRef] | None:
        """Read the complete, dated, currently trusted focus for a host renderer."""
        self._check_store()
        with self._lock:
            task = self._task
        if task is None or task.version != version or task.focus_id is None:
            return None
        with self._store.bind():
            row = self._focus(task)
            ref = source_reference(task.focus_id, "working_task") if row else None
        with self._lock:
            if self._task is not task or ref is None:
                return None
            return row["text"], str(row["ts"])[:10], ref

    def sent_source_ids(self, version: str) -> tuple[str, ...]:
        """Read still-visible canonical IDs explicitly confirmed sent by the host."""
        self._check_store()
        with self._lock:
            task, sent = self._task, self._sent
        if task is None or task.version != version:
            return ()
        with self._store.bind():
            visible = self._visible_ids(sent)
        with self._lock:
            return visible if self._task is task else ()

    def can_send(self, request: RecallRequest, packet: ContextPacket) -> bool:
        """Check again immediately before transport, using the host's current request."""
        self._check_store()
        task = self._task_for(request)
        if task is None or not packet.text or not packet.can_apply_to(request):
            return False
        mids = self._source_ids(packet)
        with self._store.bind():
            if task.focus_id is not None and self._focus(task) is None:
                return False
            if self._visible_ids(mids) != mids:
                return False
        return self._task_for(request) is task and packet.can_apply_to(request)

    def record_sent(self, request: RecallRequest, packet: ContextPacket) -> bool:
        """Record successful transport only after the host confirms it."""
        if not self.can_send(request, packet):
            return False
        mids = self._source_ids(packet)
        with self._lock:
            if self._task is None or self._task.version != request.working_version:
                return False
            retained = tuple(mid for mid in self._sent if mid not in mids)
            self._sent = (retained + mids)[-self.MAX_SENT:]
            return True

    def _recall(self, request: RecallRequest) -> ContextPacket:
        from .orchestrator import get_orchestrator

        self._check_store()
        task = self._task_for(request)
        if task is None or request.context is not None:
            reason = "working_scope_changed" if task is None else "working_context_conflict"
            return self._error(request, reason)
        if request.deadline is not None and time.monotonic() >= request.deadline:
            return self._expired(request)
        with self._store.bind():
            focus = self._focus(task)
            if focus is None and task.focus_id is not None:
                return self._error(request, "working_focus_unavailable")
            if self._task_for(request) is not task:
                return self._error(request, "working_scope_changed")
            # The existing anaphora and secret-filtering rules decide whether
            # this canonical observation contributes to the search query.
            packet = get_orchestrator().recall_request(replace(request, context=focus["text"] if focus else None))
            if focus is not None and self._focus(task) != focus:
                return self._error(request, "working_focus_changed")
        if self._task_for(request) is not task:
            return self._error(request, "working_scope_changed")
        if request.deadline is not None and time.monotonic() >= request.deadline:
            return self._expired(request)
        return packet

    def _task_for(self, request: RecallRequest) -> WorkingTask | None:
        with self._lock:
            task = self._task
        if (task is not None and request.session_id == self._session_id
                and request.task_id == task.task_id and request.scene_id == task.scene_id
                and request.working_version == task.version):
            return task
        return None

    def _check_store(self) -> None:
        bound = store_context.current()
        if bound is not None and bound is not self._store:
            raise StoreScopeError("working memory belongs to a different store binding")

    @staticmethod
    def _focus(task: WorkingTask) -> dict | None:
        mid = task.focus_id
        if mid is None or source_reference(mid, "working_task") is None:
            return None
        row = memid.get(mid)
        return row if row is not None and len(row["text"]) <= WorkingMemory.MAX_FOCUS_CHARS else None

    @staticmethod
    def _source_ids(packet: ContextPacket) -> tuple[str, ...]:
        return tuple(dict.fromkeys(ref.source_mem_id for ref in packet.evidence if ref.source_mem_id))

    @staticmethod
    def _visible_ids(mids: tuple[str, ...]) -> tuple[str, ...]:
        rows = memid.get_many(list(mids))
        return tuple(mid for mid in mids if mid in rows and (source := provenance.get(mid)) is not None
                     and source.signal != provenance.TAINTED)

    @staticmethod
    def _error(request: RecallRequest, reason: str) -> ContextPacket:
        return packet_for(request, status="error", degraded=True, reason_codes=(reason,))

    @staticmethod
    def _expired(request: RecallRequest) -> ContextPacket:
        return packet_for(request, status="expired", degraded=True, deadline_exceeded=True,
                          reason_codes=("deadline_exceeded",))
