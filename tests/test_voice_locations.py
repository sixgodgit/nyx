"""Language cues never add candidates, infer authority or change saved history."""
from types import SimpleNamespace

import pytest

from nexsandglass.language.locations import select_locations


def record(text, source="user", trust="trusted", mid="a"):
    return SimpleNamespace(content=text, memory_id=mid, trust_signal=trust, origin=source)


@pytest.mark.parametrize("query,good,bad", [
    ("What drawer is my compass in?", "My compass is in drawer A.", "My notebook is in drawer B."),
    ("Which room is my red bicycle in right now?", "Red bicycle, room five.", "Red box, room four."),
    ("我的耳机放在哪个抽屉里？", "耳机放在右侧的抽屉里。", "袜子放在最上面的抽屉里。"),
    ("Which bag is my black tea in?", "红茶放在书包。", "Black notebook in my handbag."),
    ("我的牛奶在哪个箱子里？", "Milk in the first box.", "报纸放在蓝色箱子里。"),
])
def test_shared_destination_is_not_an_object_match(query, good, bad):
    candidate = record(good)
    other = record(bad, mid="b")
    assert select_locations(query, [other, candidate], {}) == [candidate]
    assert select_locations(query, [other], {}) == []
    other.vector_score = 0.8
    assert select_locations(query, [other], {}) == [other]


@pytest.mark.parametrize("query", ["Which drawer is my pen or marker in?", "我的书和笔放在哪个柜子里？",
                                    "Which room was my dog in?", "What is in my drawer?", "它在哪里？"])
def test_open_historical_or_multi_item_question_keeps_existing_policy(query):
    items = [record("Test")]
    assert select_locations(query, items, {}) == items


TIMES = {"a": "2026-03-01 10:00:00", "b": "2026-03-02 10:00:00"}
EN = ("Where is my red scarf?", "My red scarf is in the cupboard.",
      "Correction: My red scarf is now on the chair.")
ZH = ("我的围巾现在在哪里？", "我的围巾在衣柜里。", "更正：我的围巾现在放在椅子上。")


@pytest.mark.parametrize("example", [EN, ZH])
def test_only_explicit_verified_newer_same_subject_can_displace_a_location(example):
    query, before, correction = example
    a, b = record(before), record(correction, mid="b")
    assert select_locations(query, [a, b], TIMES) == [b]
    assert select_locations(query, [b, a], TIMES) == [b]
    for stamps in ({}, dict(TIMES, b=TIMES["a"]), dict(TIMES, a="invalid"), dict(TIMES, b="2021-01-01 00:00:00")):
        assert select_locations(query, [a, b], stamps) == [a, b]
    for source, trust in [("tool", "unverified"), ("user", "unverified"), ("owner", "trusted")]:
        b = record(correction, source, trust, "b")
        assert select_locations(query, [a, b], TIMES) == [a, b]
    assert a.content == before and b.content == correction


@pytest.mark.parametrize("change", ["My red scarf is on the chair.",
                                    "Correction: My red scarf is on the chair if it is dry.",
                                    "Correction: My red scarf is on the chair?",
                                    "Correction: My blue scarf is on the chair.",
                                    "Correction: My red scarf is probably in the cupboard."])
def test_ambiguous_evidence_is_preserved(change):
    rows = [record(EN[1]), record(change, mid="b")]
    assert select_locations(EN[0], rows, TIMES) == rows
