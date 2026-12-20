"""Phase 2: metrics, selection strategies (adaptive K, MMR, near-duplicate suppression), parallel retrieval,
and citation integrity. Strategy tests are pure; the rest run against the seeded test database."""
import io
import re
import threading
import time
from dataclasses import dataclass, field

import numpy as np
import pytest

from app.core.config import get_settings
from app.core.db import connection
from app.core.security import load_principal
from app.evalkit.metrics import (duplicate_rate, evidence_coverage, ndcg_at_k, percentile, precision_at_k,
                                 recall_at_k, reciprocal_rank)
from app.services import search
from app.services.selection import (SelectionConfig, _jaccard, adaptive_count, is_near_duplicate, mmr_select,
                                     select, suppress_duplicates)
from app.services.textutil import terms


@dataclass
class C:
    chunk_id: int
    text: str = "x"
    fused: float = 0.0
    rerank: float | None = None
    embedding: object = field(default=None, repr=False)
    document_id: str = "d"
    parent_text: str = ""

    def __post_init__(self):
        self.parent_text = self.parent_text or f"parent {self.chunk_id}"


E1, E2 = np.array([1.0, 0.0]), np.array([0.0, 1.0])


# ---- metrics (hand-computed) ---------------------------------------------------------------------------
def test_metrics_match_hand_computed_values():
    ranked, rel = ["a", "b", "c", "d"], {"b", "d"}
    assert recall_at_k(ranked, rel, 2) == 0.5 and precision_at_k(ranked, rel, 2) == 0.5
    assert reciprocal_rank(ranked, rel) == 0.5 and reciprocal_rank(["z"], rel) == 0.0
    assert ndcg_at_k(ranked, {"b": 1, "d": 1}, 4) == pytest.approx(
        (1 / np.log2(3) + 1 / np.log2(5)) / (1 + 1 / np.log2(3)))
    assert ndcg_at_k(["b", "d"], {"b": 1, "d": 1}, 2) == pytest.approx(1.0)
    assert evidence_coverage(["The notice is  60 days", "x"], ["60 days", "arbitration"]) == 0.5
    assert duplicate_rate(["a", "a", "b"], lambda x, y: x == y) == pytest.approx(1 / 3)
    assert percentile(list(range(1, 11)), 50) == 5 and percentile(list(range(1, 11)), 99) == 10
    assert recall_at_k([], set(), 5) == 0.0 and precision_at_k([], {"a"}, 5) == 0.0


# ---- selection -----------------------------------------------------------------------------------------
def test_default_selection_reproduces_the_original_behaviour():
    cands = [C(i, fused=1 / (i + 1), parent_text=f"p{i % 4}") for i in range(12)]  # repeated parents
    assert [c.chunk_id for c in select(cands, SelectionConfig(k=5)).chosen] == \
           [c.chunk_id for c in search._dedupe_parents(cands, 5)]


def test_adaptive_k_follows_the_score_profile_and_respects_bounds():
    cands = [C(i, fused=f) for i, f in enumerate([0.033, 0.032, 0.031, 0.010, 0.009])]
    cfg = SelectionConfig(mode="adaptive", min_k=2, max_k=8, adaptive_floor=0.5)
    assert adaptive_count(cands, cfg) == 3
    assert adaptive_count(cands, SelectionConfig(mode="adaptive", min_k=4, adaptive_floor=0.5)) == 4
    assert adaptive_count(cands, SelectionConfig(mode="adaptive", max_k=2, adaptive_floor=0.5)) == 2
    assert adaptive_count(cands[:1], cfg) == 1  # never more than exist
    logits = [C(1, rerank=2.0), C(2, rerank=1.5), C(3, rerank=-3.0)]
    assert adaptive_count(logits, cfg) == 2  # reranker logits are handled, including negatives


def test_mmr_prefers_a_different_passage_over_a_near_copy():
    a, a_copy, b = C(1, fused=0.033, embedding=E1), C(2, fused=0.032, embedding=E1), C(3, fused=0.020, embedding=E2)
    assert [c.chunk_id for c in mmr_select([a, a_copy, b], 2, lam=0.5)] == [1, 3]
    assert [c.chunk_id for c in mmr_select([a, a_copy, b], 2, lam=1.0)] == [1, 2]  # lambda=1 is plain ranking


def test_near_duplicates_are_suppressed_but_an_exception_clause_survives():
    main = "Either party may terminate this agreement by giving sixty days written notice to the other party."
    exc = main + " This right does not apply during the lock-in period unless the licensee is in breach."
    cfg = SelectionConfig(dedupe=True)
    a, copy, with_exception = (C(1, text=main, embedding=E1), C(2, text=main, embedding=E1),
                               C(3, text=exc, embedding=E1))  # same vector on purpose: text must decide
    assert _jaccard(terms(main), terms(exc)) < cfg.dedupe_overlap
    assert is_near_duplicate(a, copy, cfg) and not is_near_duplicate(a, with_exception, cfg)
    kept, dropped = suppress_duplicates([a, copy, with_exception], cfg)
    assert [c.chunk_id for c in kept] == [1, 3] and dropped == {1: [2]}


def test_selection_reports_what_it_suppressed_only_for_chosen_items():
    main = "The licence fee is payable monthly in advance by bank transfer on the fifth day."
    sel = select([C(1, text=main, fused=3, embedding=E1), C(2, text=main, fused=2, embedding=E1),
                  C(3, text="Courts at Mumbai have jurisdiction over every dispute.", fused=1, embedding=E2)],
                 SelectionConfig(dedupe=True, k=5))
    assert [c.chunk_id for c in sel.chosen] == [1, 3] and sel.suppressed == {1: [2]}


# ---- parallel retrieval ---------------------------------------------------------------------------------
QUESTIONS = ["What is the termination notice period in the Mehta lease?", "When is the next date of hearing?",
             "How many days of earned leave do staff get?", "What interest applies to delayed payments?"]


def sig(cands):
    return [(c.chunk_id, c.vector_rank, c.lexical_rank, round(c.fused, 9)) for c in cands]


def test_parallel_retrieval_returns_exactly_what_sequential_returns(seeded):
    user = load_principal(seeded["anita@demo.law"])
    for q in QUESTIONS:
        seq = search.retrieve(user, q, parallel=False)
        par = search.retrieve(user, q, parallel=True)
        assert seq and sig(seq) == sig(par)


def test_dense_and_lexical_modes_use_only_their_own_search(seeded):
    user = load_principal(seeded["anita@demo.law"])
    q = QUESTIONS[0]
    assert all(c.lexical_rank is None and c.vector_rank for c in search.retrieve(user, q, mode="dense"))
    lex = search.retrieve(user, q, mode="lexical")
    assert lex and all(c.vector_rank is None and c.lexical_rank for c in lex)


def test_parallel_queries_are_bounded_and_keep_their_order(monkeypatch):
    gauge = {"now": 0, "max": 0}
    lock = threading.Lock()

    def fake_fetch(sql, params):
        with lock:
            gauge["now"] += 1
            gauge["max"] = max(gauge["max"], gauge["now"])
        time.sleep(0.05)
        with lock:
            gauge["now"] -= 1
        return [{"i": params["i"]}]

    monkeypatch.setattr(search, "_fetch", fake_fetch)
    monkeypatch.setattr(get_settings(), "retrieval_workers", 3)
    out = search.run_queries([("q", {"i": i}) for i in range(9)], parallel=True)
    assert [r[0]["i"] for r in out] == list(range(9)) and gauge["max"] <= 3


# ---- strategies end to end -----------------------------------------------------------------------------
STRATEGIES = {
    "adaptive": {"select_mode": "adaptive"},
    "mmr": {"mmr_lambda": 0.7},
    "dedupe": {"dedupe_near_duplicates": True},
    "parallel": {"retrieval_parallel": True},
    "all": {"select_mode": "adaptive", "mmr_lambda": 0.7, "dedupe_near_duplicates": True, "retrieval_parallel": True},
}


@pytest.fixture
def strategy(monkeypatch):
    def apply(name):
        for k, v in STRATEGIES[name].items():
            monkeypatch.setattr(get_settings(), k, v)
    return apply


@pytest.mark.parametrize("name", list(STRATEGIES))
def test_every_strategy_still_answers_the_demo_questions_with_citations(client, as_user, strategy, name):
    strategy(name)
    h = as_user("priya@demo.law")
    a = client.post("/v1/ask", json={"question": QUESTIONS[0]}, headers=h).json()
    assert not a["refused"] and "60 days" in a["answer"]
    b = client.post("/v1/ask", json={"question": QUESTIONS[1]}, headers=h).json()
    assert not b["refused"] and "14 January 2027" in b["answer"]
    off = client.post("/v1/ask", json={"question": "Which cricket team won the 1983 world cup?"}, headers=h).json()
    assert off["refused"]


@pytest.mark.parametrize("name", list(STRATEGIES))
def test_no_strategy_weakens_isolation(client, as_user, strategy, name):
    strategy(name)
    h = as_user("rohan@demo.law")
    for q in ("What is the termination notice period in the Mehta lease?", "What did Mehta instruct on the call?"):
        ask = client.post("/v1/ask", json={"question": q}, headers=h).json()
        qry = client.post("/v1/query", json={"question": q}, headers=h).json()
        bad = lambda t: "Mehta" in t or "Seabreeze" in t
        assert not any(bad(c["title"]) for c in ask["citations"]) and "60 days" not in ask["answer"]
        assert not any(bad(e["title"]) for e in qry["evidence"])


def test_suppressed_duplicates_stay_traceable_in_evidence(client, as_user, strategy, monkeypatch):
    text = b"The wombat handling procedure requires two keepers and a signed log sheet at every feeding."
    for title in ("Wombat procedure A", "Wombat procedure B"):
        r = client.post("/v1/documents", files={"file": ("w.txt", io.BytesIO(text), "text/plain")},
                        data={"visibility": "firm", "title": title}, headers=as_user("anita@demo.law"))
        assert r.status_code == 202
    q = {"question": "What does the wombat handling procedure require?", "limit": 10}
    h = as_user("priya@demo.law")
    plain = [e for e in client.post("/v1/query", json=q, headers=h).json()["evidence"] if "Wombat" in e["title"]]
    assert {e["title"] for e in plain} == {"Wombat procedure A", "Wombat procedure B"}
    strategy("dedupe")
    deduped = [e for e in client.post("/v1/query", json=q, headers=h).json()["evidence"] if "Wombat" in e["title"]]
    assert len(deduped) == 1
    folded = deduped[0]["provenance"][0]["suppressed_duplicates"]
    assert len(folded) == 1 and folded[0].startswith("document:")


# ---- citation integrity --------------------------------------------------------------------------------
@pytest.mark.parametrize("name", ["adaptive", "all"])
def test_citations_are_contiguous_and_trace_to_original_text(client, as_user, strategy, name):
    strategy(name)
    for q in QUESTIONS[:3]:
        body = client.post("/v1/ask", json={"question": q}, headers=as_user("priya@demo.law")).json()
        if body["refused"]:
            continue
        cites = body["citations"]
        assert [c["n"] for c in cites] == list(range(1, len(cites) + 1))
        used = {int(n) for n in re.findall(r"\[(\d+)\]", body["answer"])}
        assert used and used <= {c["n"] for c in cites}
        for c in cites:
            with connection() as conn:
                row = conn.execute("SELECT text, parent_text FROM chunks WHERE id = %s", (c["chunk_id"],)).fetchone()
            assert c["quote"] == row["text"][:700] and c["quote"] in c["passage"]
            assert c["passage"] == row["parent_text"] and c["evidence_id"] == f"chunk:{c['chunk_id']}"


def test_clauses_differing_only_in_a_number_or_a_name_are_never_merged():
    """Near-identical wording with a different figure or party is a different fact, not a duplicate."""
    base = ("Either party may terminate this agreement by giving {n} days written notice to Aurora Textiles "
            "and the other party, and all pending purchase orders shall continue until delivery is complete.")
    cfg = SelectionConfig(dedupe=True)
    sixty, ninety = C(1, text=base.format(n="60"), embedding=E1), C(2, text=base.format(n="90"), embedding=E1)
    other_party = C(3, text=base.format(n="60").replace("Aurora", "Zorvex"), embedding=E1)
    spelled = C(4, text=base.format(n="sixty"), embedding=E1)
    assert _jaccard(terms(sixty.text), terms(ninety.text)) >= cfg.dedupe_overlap  # word overlap alone would merge them
    assert not is_near_duplicate(sixty, ninety, cfg)
    assert not is_near_duplicate(sixty, other_party, cfg)
    assert not is_near_duplicate(sixty, spelled, cfg)
    assert is_near_duplicate(sixty, C(5, text=sixty.text, embedding=E1), cfg)


def test_hnsw_ef_search_is_scoped_to_the_query_and_does_not_leak(seeded, monkeypatch):
    monkeypatch.setattr(get_settings(), "hnsw_ef_search", 123)
    seen = {}
    real = search._tune

    def spy(conn):
        real(conn)
        seen["during"] = conn.execute("SHOW hnsw.ef_search").fetchone()["hnsw.ef_search"]

    monkeypatch.setattr(search, "_tune", spy)
    assert search.retrieve(load_principal(seeded["anita@demo.law"]), QUESTIONS[0], parallel=False)
    monkeypatch.setattr(get_settings(), "hnsw_ef_search", None)
    with connection() as conn:
        after = conn.execute("SHOW hnsw.ef_search").fetchone()["hnsw.ef_search"]
    assert seen["during"] == "123" and after == "40"
