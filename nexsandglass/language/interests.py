"""Small, conservative set of explicit first-person interests for Pulse."""
from __future__ import annotations

import re
import unicodedata

from .assertions import assertion_state


def normalize(value: str) -> str:
    return unicodedata.normalize("NFKC", value).casefold().replace("’", "'")


# Only standalone statements. Neither quoted examples nor incidental mentions
# in longer messages establish a preference. A possible retraction vetoes it.
_STATEMENT = re.compile(
    r"(?:我(?:现在|一直|最近)?(?:很|非常|特别)?(?:喜欢|热爱|关注|想研究|正在研究)\s*(?P<zh>.+?)"
    r"|我(?:现在|一直|最近)?对\s*(?P<about>.+?)\s*(?:很|非常|特别)?感兴趣"
    r"|i (?:really )?(?:like|love|enjoy|follow|want to study) (?P<en>.+?)"
    r"|i(?: am|'m) (?:really )?(?:interested in|working on|studying) (?P<in>.+?))"
    r"[。.!]?"
)
_VETO = re.compile(
    r"不|别|没|讨厌|反感|取消|停止|忘掉|忘记|算了|放弃|以前|曾经|"
    r"\b(?:no|not|never|stop(?:ped)?|don't|dislike|hate|forget|avoid|lost interest|"
    r"used to|uninterested|unfollow|ignore|quit|done with|over it)\b"
)


def interest_match(text: str, topics: set[str]) -> tuple[str | None, set[str]]:
    """Return one exact affirmation or conservative vetoes for pending labels."""
    value = normalize(text.strip())
    hits = {label for label in topics if label in value}
    if not hits:
        return None, set()
    if _VETO.search(value):
        return None, hits
    match = _STATEMENT.fullmatch(value)
    if match and assertion_state(value) == "affirmed":
        label = next(group for group in match.groups() if group).strip()
        if label in hits:
            return label, set()
    return None, set()
