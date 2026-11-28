"""LANG-06 joint contracts run against the actual off-backend product path."""
import json
from pathlib import Path
from types import SimpleNamespace

import pytest

from benchmarks.language_acceptance_eval import evaluate_case, offline
from nexsandglass.core import memid, relevance
from nexsandglass.language.query import plan

CASES = json.loads((Path(__file__).resolve().parents[1]/
                   "benchmarks/fixtures/language_acceptance_v1.json").read_text())["cases"]


@pytest.mark.parametrize("case", CASES, ids=lambda c:c["id"])
def test_joint_language_lifecycle_and_host_filtering(tmp_path, monkeypatch, case):
    monkeypatch.setenv("NYX_EMBED", "off")
    with offline() as attempts:
        try:
            result = evaluate_case(case, tmp_path)
        finally:
            memid.close_store_connections()
    assert not attempts
    assert result["passed"], [name for name,passed in result["checks"].items() if not passed]


@pytest.mark.parametrize("route", ["search_router", "shadow", "wthread"])
def test_lexical_or_belief_votes_do_not_override_explicit_facet_conflicts(route):
    records = [SimpleNamespace(content=text, provenance=route, vector_score=None) for text in (
        "I am allergic to peanuts, but peanut oil is unassessed.",
        "My daughter is allergic to peanuts.",
        "I am allergic to peanut oil.",
    )]
    assert relevance.keep("Am I allergic to peanuts?", records) == records[:1]
    # Explicit multi-person comparisons retain both sources, including negation.
    assert relevance.keep("Compare what I said about peanuts and my daughter.", records)[:2] == records[:2]


@pytest.mark.parametrize("query,owner,family", [
    ("What is my email address?", "My email is a@example.com.", "My daughter's email is b@example.net."),
    ("我的邮箱是什么？", "我的邮箱是 a@example.com。", "我女儿的邮箱是 b@example.net。"),
    ("我的電話是多少？", "我的電話是 123456789。", "我女兒的電話是 987654321。"),
])
def test_possessive_identifiers_keep_known_subject_boundaries(query, owner, family):
    assert plan(query).compatible(owner)
    assert not plan(query).compatible(family)
    assert plan("Compare my daughter and me.").compatible(owner)
    assert plan("Compare my daughter and me.").compatible(family)


def test_general_and_unknown_cues_keep_their_existing_scope():
    items=[SimpleNamespace(content="The service needs a new deployment.", provenance="wthread", vector_score=None)]
    assert relevance.keep("What should I do?", items) == items
    assert plan("How do Morgan and Mavis use their laptops?").subject is None


@pytest.mark.parametrize("role", ["daughter", "son", "wife"])
def test_derived_fact_subjects_obey_the_same_explicit_scope(role):
    rows = [SimpleNamespace(content=text, provenance="wthread", vector_score=None) for text in (
        "user email is owner@example.com", f"user's {role} email is family@example.net")]
    assert relevance.keep("What is my email?", rows) == rows[:1]
    assert relevance.keep(f"Compare my {role} and me.", rows) == rows
