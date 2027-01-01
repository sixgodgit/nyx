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
    r"(?:我(?:现在|一直|最近)?(?:很|非常|特别)?(?:喜欢|热爱|想研究|(?:正?在)?(?:研究|关注))\s*(?P<zh>.+?)"
    r"|我(?:现在|一直|最近)?对\s*(?P<about>.+?)\s*(?:很|非常|特别)?感兴趣"
    r"|i (?:really )?(?:like|love|enjoy|follow|want to study) (?P<en>.+?)"
    r"|i(?: am|'m) (?:really )?(?:interested in|working on|studying|following|learning about|into) (?P<in>.+?)"
    r"|i(?: have|'ve) been following (?P<ongoing>.+?))"
    r"[。.!]?"
)
_VETO = re.compile(
    r"不|(?<!特)别|没|讨厌|反感|取消|停止|忘掉|忘记|算了|放弃|以前|曾经|失去(?:了)?兴趣|厌倦|腻了|"
    r"\b(?:no|not|never|stop(?:ped)?|don't|dislike|hate|forget|avoid|lost interest|"
    r"used to|uninterested|unfollow|ignore|quit|done with|over it|tired of|sick of|fed up with)\b"
)


def _mentions(value: str, label: str) -> bool:
    # Preserve Chinese adjacency (我喜欢AI), but "art" inside "startups"
    # cannot retract an earlier interest in art.
    if label not in value:
        return False
    return re.search(r"(?<![a-z0-9_])" + re.escape(label) + r"(?![a-z0-9_])", value) is not None


def interest_match(text: str, topics: set[str]) -> tuple[str | None, set[str]]:
    """Return one exact affirmation or conservative vetoes for pending labels."""
    value = normalize(text.strip())
    hits = {label for label in topics if _mentions(value, label)}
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
