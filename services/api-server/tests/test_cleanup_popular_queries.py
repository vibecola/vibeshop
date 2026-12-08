"""Тесты scripts/cleanup_popular_queries.py: план чистки popular_queries."""
import importlib.util
from pathlib import Path

from app.services.search import popular_query_doc_id

_SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "cleanup_popular_queries.py"
_spec = importlib.util.spec_from_file_location("cleanup_popular_queries", _SCRIPT)
cleanup = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(cleanup)


def _doc(q: str, count: int, doc_id: str | None = None) -> dict:
    return {"id": doc_id or f"old_{q}", "q": q, "count": count, "is_public": True}


def test_highlight_artifacts_merge_into_the_typed_query():
    docs = [
        _doc("Кровать кровать", 46),
        _doc("Кровати кровать", 14),
        _doc("Кровать", 15, popular_query_doc_id("Кровать")),
        _doc("Кварц-<mark>винил</mark> spc)", 5),
    ]

    upserts, stale = cleanup.plan(docs)

    by_q = {doc["q"]: doc for doc in upserts}
    assert by_q["Кровать"]["count"] == 46 + 15
    assert by_q["Кровать"]["id"] == popular_query_doc_id("Кровать")
    assert by_q["Кровати"]["count"] == 14
    assert by_q["Кварц-винил spc"]["count"] == 5
    assert "old_Кровать кровать" in stale
    assert popular_query_doc_id("Кровать") not in stale


def test_junk_is_dropped():
    upserts, stale = cleanup.plan([_doc("*", 1378), _doc("ап", 4)])

    assert upserts == []
    assert set(stale) == {"old_*", "old_ап"}


def test_second_run_changes_nothing():
    first, _ = cleanup.plan([_doc("Диван диваны", 21), _doc("Детскую,", 50)])

    upserts, stale = cleanup.plan(first)

    assert upserts == []
    assert stale == []
