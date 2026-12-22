"""Optional Hermes observation hooks. No prompts or responses are retained.

A provider may be loaded more than once. Hermes replaces fallback hooks on
reload, so callbacks must find exactly one live provider for this profile and
session. Ambiguous, unsupported or incomplete requests remain unconfirmed.
"""
from __future__ import annotations

from hashlib import sha256
import math
import os
import threading
import weakref

from . import hermes_home

_providers = weakref.WeakSet()
_guard = threading.Lock()
_MAX_CHARS = 512_000


def register(ctx, provider):
    hook = getattr(ctx, "register_hook", None)
    if not callable(hook):
        return
    try:
        # Never leave positive callbacks installed without the error handler.
        hook("api_request_error", _error)
        hook("pre_api_request", _pre)
        hook("post_api_request", _post)
        with _guard:
            _providers.add(provider)
    except Exception:
        # Older hosts may not have these callback names.
        return


def _matches(item, text):
    """Match a whole block, including its framing, among Hermes' joined blocks."""
    if isinstance(text, list):
        # Cacheable system prompts may use separate text parts. Never join
        # fragments across boundaries or count tool/image metadata.
        parts = [part["text"] for part in text if isinstance(part, dict)
                 and part.get("type") in ("text", "input_text") and isinstance(part.get("text"), str)]
        return sum(map(len, parts)) <= _MAX_CHARS and any(_matches(item, part) for part in parts)
    if not isinstance(text, str) or not item.length <= len(text) <= _MAX_CHARS:
        return False
    start = 0
    for _ in range(512):
        end = start + item.length
        if end > len(text):
            break
        if (end == len(text) or text.startswith("\n\n", end)) and (
                sha256(text[start:end].encode()).hexdigest() == item.trace.text_sha256):
            return True
        sep = text.find("\n\n", start)
        if sep < 0:
            break
        start = sep + 2
    return False


def _latest_memory(messages):
    """Look only in the latest user turn and only inside Hermes' own envelope."""
    if not isinstance(messages, list):
        return None
    content = next((msg.get("content") for msg in reversed(messages)
                    if isinstance(msg, dict) and msg.get("role") == "user"), None)
    if isinstance(content, list):
        parts = [part["text"] for part in content if isinstance(part, dict)
                 and part.get("type") in ("text", "input_text") and isinstance(part.get("text"), str)
                 and "<memory-context>" in part["text"]]
        content = parts[0] if len(parts) == 1 else None
    if not isinstance(content, str) or len(content) > _MAX_CHARS:
        return None
    if content.count("<memory-context>") != 1 or content.count("</memory-context>") != 1:
        return None
    from agent.memory_context import build_memory_context_block
    prefix, _, suffix = build_memory_context_block("NYX_BLOCK").partition("NYX_BLOCK")
    before, found, rest = content.partition(prefix)
    if not found or (before and not before.endswith("\n\n")):
        return None
    result, found, after = rest.partition(suffix)
    return result if found and (not after or after.startswith("\n\n")) else None


def _active(provider, session, home):
    return (provider._voice_recall_open and provider._session_id == session
            and getattr(provider, "_delivery_home", None) == home
            and not provider._voice_archive_active and not provider._voice_transitions)


def _candidates(session, home):
    return [p for p in _providers if _active(p, session, home)]


def session_report(session):
    """Return counts only for a unique active provider in this chat."""
    home = hermes_home()
    if not home or not session:
        return None
    home = os.path.realpath(home)
    with _guard:
        candidates = _candidates(session, home)
    if len(candidates) != 1:
        return None
    provider, = candidates
    with provider._lock:
        if _active(provider, session, home):
            return provider._deliveries.report("", session=session)
    return None


def _dispatch(event, session, turn, request, started, system=None, messages=None):
    if type(session) is not str or not 0 < len(session) <= 256:
        return
    home = hermes_home()
    if not home:
        return
    home = os.path.realpath(home)
    valid = (all(type(v) is str and 0 < len(v) <= 256 for v in (turn, request))
             and type(started) in (int, float) and 0 < started < math.inf)
    key = (turn, request, started)
    with _guard:
        candidates = _candidates(session, home)
        if len(candidates) != 1 or not valid:
            for provider in candidates:
                provider._deliveries.attempt = None
            return
        provider, = candidates
        window = provider._deliveries
        # Both ID and start time can repeat across retries. Retire a match
        # before trying the slow profile lock, even if a callback must skip it.
        if event == "pre":
            token = window.attempt = (key, ())
        elif window.attempt and window.attempt[0] == key:
            _, matches = window.attempt
            window.attempt = None
            if event != "post" or not matches:
                return
        else:
            return

    if not provider._lock.acquire(blocking=False):
        return
    try:
        if not _active(provider, session, home) or provider._deliveries is not window:
            return
        if event == "pre":
            matches = []
            for channel in ("hermes_system", "hermes_prefetch"):
                trace = provider._context_traces.get(channel)
                if trace is None or trace.session_id != session:
                    continue
                item = window.lookup(channel, trace.request_id)
                if item and item.sent is None and _matches(
                        item, system if channel == "hermes_system" else _latest_memory(messages)):
                    matches.append((channel, trace.request_id, trace.text_sha256))
            with _guard:
                if window.attempt is token:
                    window.attempt = (key, matches) if matches else None
        else:
            for channel, rid, digest in matches:
                if provider.confirm_context(channel, rid, text_sha256=digest, stage="sent"):
                    provider.confirm_context(channel, rid, text_sha256=digest, stage="applied")
    except Exception:
        # Observation must not surface request data or interrupt a model call.
        return
    finally:
        provider._lock.release()


def _pre(*, session_id, turn_id, api_request_id, started_at, system_prompt=None, request_messages=None):
    _dispatch("pre", session_id, turn_id, api_request_id, started_at, system_prompt, request_messages)


def _post(*, session_id, turn_id, api_request_id, started_at):
    _dispatch("post", session_id, turn_id, api_request_id, started_at)


def _error(*, session_id, turn_id, api_request_id, started_at):
    _dispatch("error", session_id, turn_id, api_request_id, started_at)
