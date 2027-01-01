"""Read-only, profile-pinned interest hints for a trusted Pulse host."""
from __future__ import annotations

from contextlib import closing
from datetime import datetime, timedelta
import os
from pathlib import Path
import re
import sqlite3
import time
import unicodedata

import nexsandglass_hermes as hermes
from nexsandglass.core import clock, memid, provenance, secret_filter, sqlite_open, store_context
from nexsandglass.language.interests import interest_match, normalize


def _labels(topics):
    if type(topics) is not tuple or not 1 <= len(topics) <= 12:
        return {}
    labels = {}
    for topic in topics:
        if (type(topic) is not str or not 2 <= len(topic) <= 48
                or not topic.isprintable() or topic != topic.strip()
                or not re.fullmatch(r"[^\W_][\w .+#-]{1,47}", unicodedata.normalize("NFKC", topic))
                or secret_filter.scrub(topic, mode="on").findings):
            return {}
        labels[normalize(topic)] = topic
    return labels


def _database(provider, home):
    # Background access must never fall back to a shared global default.
    if not home or not Path(home).is_absolute():
        return None
    profile = Path(home).resolve(strict=True)
    active = hermes.hermes_home()
    if not active or Path(active).resolve(strict=True) != profile:
        return None
    if provider._hermes_home and Path(provider._hermes_home).resolve(strict=True) != profile:
        return None
    config = hermes.load_config(str(profile))
    pinned = config.get("data_dir")
    if not isinstance(pinned, str) or not Path(pinned).expanduser().is_absolute():
        return None
    root = Path(pinned).expanduser().resolve(strict=True)
    if Path(hermes.resolve_data_dir(str(profile))).resolve(strict=True) != root:
        return None
    switches = [config.get("follow_ups", "on"), os.getenv("NYX_FOLLOW_UPS", "on"),
                provider._config.get("follow_ups", "on")]
    for scope in (getattr(provider, "_store_context", None), store_context.current()):
        if scope:
            if Path(scope.data_dir) != root:
                return None
            switches.append(scope.settings.get("NYX_FOLLOW_UPS", "on"))
    if any(str(value).strip().lower() not in ("on", "1", "true", "yes") for value in switches):
        return None
    if any(os.path.lexists(root / name) for name in ("follow_ups.json", "recording_paused.json")):
        return None
    db = root / memid.DB_NAME
    if not db.is_file() or any(db.with_name(db.name + ext).is_symlink()
                               for ext in ("", "-wal", "-shm", "-journal")):
        return None
    return db


# Bound the scan before filtering or joining. SQL never returns IDs, assistant
# turns, quarantined records or sources lacking a trusted write-time binding.
# Backfilled history can arrive after a retraction. Resolve by the recorded
# time within the bounded window, then by write order for identical times.
_RECENT = """
    SELECT m.ts, m.text FROM memories AS m CROSS JOIN provenance AS p ON m.mem_id=p.mem_id
    WHERE m.seq >= COALESCE((SELECT seq FROM memories ORDER BY seq DESC LIMIT 1 OFFSET 2047), 0)
      AND m.sender='user' AND m.deleted_at IS NULL AND length(m.text) BETWEEN 1 AND 512
      AND p.origin='user' AND p.origin_class='principal' AND p.bound=1
      AND p.signal='trusted' AND p.sensitive=0
    ORDER BY julianday(m.ts) DESC, m.seq DESC
"""


def read(provider, *, hermes_home, topics):
    """The host supplies authorized labels. Never initialize or repair a store."""
    try:
        labels = _labels(topics)
        db = _database(provider, hermes_home) if labels else None
        if not db:
            return ()
        now = clock.now()
        deadline = time.monotonic() + 0.25
        hints = []
        pending = set(labels)
        with closing(sqlite_open.connect_readonly(str(db))) as conn:
            conn.execute("PRAGMA temp_store=MEMORY")  # keep the bounded sort off disk
            conn.set_progress_handler(lambda: int(time.monotonic() >= deadline), 1000)
            for ts, text in conn.execute(_RECENT):
                if time.monotonic() >= deadline:
                    break
                stamp = datetime.fromisoformat(ts)
                if not now - timedelta(days=365) <= stamp <= now:
                    continue
                label, vetoes = interest_match(text, pending)
                pending.difference_update(vetoes)
                if (label and stamp.date() < now.date() and not provenance.screen(text)
                        and not secret_filter.has_mark(text)
                        and not secret_filter.scrub(text, mode="on").findings):
                    hints.append({"topic": labels[label], "date": stamp.date().isoformat()})
                    pending.remove(label)
                if not pending:
                    break
        if hints and _database(provider, hermes_home) == db:
            return tuple(hints)
    except (OSError, sqlite3.Error, ValueError, TypeError, RuntimeError):
        pass
    return ()
