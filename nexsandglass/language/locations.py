"""Conservative location cues for final, canonical voice candidates only."""
from __future__ import annotations

from datetime import datetime
import re
import unicodedata

from .query import plan

# Extract the object separately from the destination in a storage question.
# Leave historical, multi-object, open-ended and unsupported forms alone.
_EN_SLOT = re.compile(
    r"(?:which|what) (?:locker|box|drawer|bag|cabinet|shelf|room|bin|folder|pocket) "
    r"(?:is|are) my(?: ([a-z0-9' -]{1,70}?))?(?: (?:in|on)(?: now)?)?")
_ZH_SLOT = re.compile(
    r"我的([\w -]{1,48}?)(?:现在|現在)?(?:放|装|存|藏|收)?在哪(?:个|個|只|層|层|间|間)"
    r"(?:柜子?|櫃子?|抽屉|抽屜|箱子?|盒子?|包|袋子?|房间|房間|文件夹|架子?)(?:里|裡|上|中)?")
_EN_WHERE = re.compile(r"where (?:is|are) my ([a-z0-9' -]{1,70}?)(?: now)?")
_ZH_WHERE = re.compile(r"我的([\w -]{1,48}?)(?:现在|現在)?(?:放|存|藏)?在哪(?:里|裡|儿|兒)")


def _normalize(text):
    return " ".join(unicodedata.normalize("NFKC", text).casefold().replace("’", "'").split())


def _matches_object(name, text):
    # A match on the shared destination alone cannot identify the object.
    # Preserve the existing cross-language concept route (e.g. coffee / 咖啡).
    from nexsandglass.core.relevance import content_terms, matches
    cue = plan(name)
    if cue.concepts and cue.matches(text):
        return True
    if name.isascii():
        # Require the head noun, rather than a possessive or colour alone.
        noun = name.split()[-1]
        return bool(re.search(r"(?<![a-z0-9])" + re.escape(noun) + r"(?![a-z0-9])", text))
    terms = content_terms(name)
    return not terms or bool(matches(terms, text))


def _position(text, name, english):
    """Recognize only direct statements and explicitly marked replacements."""
    item = re.escape(name)
    if english:
        match = re.match(r"(correction: *)?my " + item +
                         r" (?:is|are) (?:now )?(?:in|on|at|under|inside) \S", text)
    else:
        match = re.match(r"(更正: *)?我的" + item + r"(?:现在|現在)?(?:放|存|藏)?在\S", text)
    if not match or "?" in text or re.search(r"\b(?:if|unless|maybe|probably)\b|如果|可能|也许|假如", text):
        return None
    return bool(match[1])


def select_locations(query, objects, timestamps):
    """Narrow supported storage questions before whole-record budget packing.

    Only supersede older direct assertions about exactly the requested object
    when a later, trusted, explicit correction is itself an eligible candidate.
    No extra record lookup or change to the original evidence.
    """
    query = _normalize(query).rstrip(".。?!！")
    query = re.sub(r"(?: right now| please|, please)$", "", query)
    for pattern in (_EN_SLOT, _ZH_SLOT, _EN_WHERE, _ZH_WHERE):
        match = pattern.fullmatch(query)
        if match:
            break
    else:
        return objects
    if not match[1]:  # An interrupted "Which drawer is my ..." has no object.
        return []
    name = match[1].strip()
    if not name or re.search(
            r"\b(?:and|or|was|were|before|yesterday|previously|oldest)\b|和|与|或|以前|之前|原来|昨天", name):
        return objects
    english = pattern in (_EN_SLOT, _EN_WHERE)
    rows = []
    corrected = {}
    for obj in objects:
        text = _normalize(obj.content[:8000])
        if (pattern in (_EN_SLOT, _ZH_SLOT, _ZH_WHERE) and getattr(obj, "vector_score", None) is None
                and not _matches_object(name, text)):
            continue
        stamp = None
        if obj.trust_signal == "trusted" and obj.origin:
            correction = _position(text, name, english)
            if correction is not None:
                try:
                    stamp = datetime.strptime(timestamps[obj.memory_id], "%Y-%m-%d %H:%M:%S")
                except (KeyError, TypeError, ValueError):
                    pass
                if stamp and correction:
                    corrected[obj.origin] = max(corrected.get(obj.origin, stamp), stamp)
        rows.append((obj, stamp))
    return [obj for obj, stamp in rows if not stamp or stamp >= corrected.get(obj.origin, stamp)]
