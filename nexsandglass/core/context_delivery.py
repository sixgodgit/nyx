"""Bounded, process-local observations of final, evidence-bearing packets.

Only the owning provider calls these methods, under its profile lock. A request
hash binds an observation to the exact rendered block. It is not a credential.
"""
from __future__ import annotations

from dataclasses import dataclass
import time
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from nexsandglass.runtime.host_context import HostTrace

CHANNELS = ("hermes_system", "hermes_prefetch", "conduit_voice", "conduit_voice_recall")
MAX_RECORDS = 128
MAX_AGE = 120.0


@dataclass
class Delivery:
    trace: HostTrace
    length: int
    followups: tuple
    created: float
    stage: str = "generated"
    queued: bool | None = None
    sent: bool | None = None
    applied: bool | None = None
    used: tuple[str, ...] | None = None

    def export(self):
        return dict(self.trace.to_dict(), stage=self.stage, queued=self.queued,
                    sent=self.sent, applied=self.applied, used_evidence_ids=self.used,
                    model_used=None if self.used is None else bool(self.used))

    def advance(self, stage, used=None):
        """One-way transitions. A replay must not restart a cooldown."""
        if stage != "assessed" and used is not None:
            return False
        if stage == "queued" and self.stage == "generated":
            self.queued = True
        elif stage in ("sent", "failed") and self.sent is None:
            self.sent = stage == "sent"
        elif stage in ("applied", "rejected") and self.sent and self.applied is None:
            self.applied = stage == "applied"
        elif stage == "assessed" and self.applied and self.used is None:
            if not isinstance(used, (tuple, list)) or len(used) > len(self.trace.evidence_ids):
                return False
            ids = tuple(used)
            if (not all(isinstance(mid, str) and mid in self.trace.evidence_ids for mid in ids)
                    or len(ids) != len(set(ids))):
                return False
            self.used = ids
        else:
            return False
        self.stage = stage
        return True


class DeliveryWindow:
    def __init__(self):
        self.records = {}
        self.attempt = None

    def remember(self, packet, trace):
        if (packet.channel not in CHANNELS or not packet.text or not trace.evidence_ids
                or packet.stage != "context" or packet.status not in ("ready", "partial")):
            return None
        events = tuple((ref.source_mem_id, ref.memory_id.removeprefix("followup:"))
                       for ref in packet.evidence if ref.retrieval_source == "followups"
                       and ref.source_mem_id and ref.memory_id.startswith("followup:"))
        if len(self.records) >= MAX_RECORDS:
            self.records.pop(next(iter(self.records)))
        self.records[trace.request_id] = Delivery(trace, len(packet.text), events, time.monotonic())
        return trace.request_id

    def lookup(self, channel, request_id):
        item = self.records.get(request_id)
        return item if item and item.trace.channel == channel else None

    def describe(self, trace):
        item = self.records.get(trace.request_id)
        if item:
            return item.export()
        return dict(trace.to_dict(), queued=None, model_used=None, used_evidence_ids=None)

    def report(self, channel, *, session=None):
        rows = [v for v in self.records.values() if (not channel or v.trace.channel == channel)
                and (session is None or (v.trace.session_id == session and v.trace.channel.startswith("hermes_")))]
        return dict(generated=len(rows), queued=sum(v.queued is True for v in rows),
                    sent=sum(v.sent is True for v in rows), failed=sum(v.sent is False for v in rows),
                    applied=sum(v.applied is True for v in rows), rejected=sum(v.applied is False for v in rows),
                    assessed=sum(v.used is not None for v in rows), model_used=sum(bool(v.used) for v in rows))
