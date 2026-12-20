"""Retrieval benchmark for this repository: quality, duplicate behaviour, isolation and latency per strategy.

    PYTHONPATH=api python eval/bench.py [--reps 10] [--sweep]

Builds a throwaway database, seeds the demo corpus, adds a synthetic duplicate-heavy corpus, then runs each
retrieval strategy over the gold questions (eval/datasets/legal_gold.json). Writes eval/reports/phase2_bench.{md,json}.

Read the caveats in the report. Defaults use the offline hash embedder (word-hash vectors, no semantics) and
no reranker, so absolute numbers say little about production; the comparison between strategies on the same
data is what this is for. Corpora are small. Nothing here supports a claim about real-world accuracy.
"""
from __future__ import annotations

import argparse
import json
import os
import resource
import sys
import tempfile
import time
from datetime import date
from itertools import product
from pathlib import Path

ROOT = Path(__file__).resolve().parent
ADMIN_URL = os.environ.get("FM_TEST_ADMIN_URL", "postgresql://fm:fm@localhost:5432/postgres")
BENCH_DB = "firm_memory_bench"
os.environ.setdefault("FM_DATABASE_URL", f"postgresql://fm:fm@localhost:5432/{BENCH_DB}")
os.environ.setdefault("FM_EMBED_PROVIDER", "hash")
os.environ.setdefault("FM_EMBED_DIM", "512")
os.environ.setdefault("FM_LLM_PROVIDER", "extractive")
os.environ.setdefault("FM_DATA_DIR", tempfile.mkdtemp(prefix="fm-bench-"))
os.environ.setdefault("FM_SECRET_KEY", "bench-secret-key-that-is-at-least-32-bytes")
os.environ.setdefault("FM_MIN_SIMILARITY", "0.30")

import psycopg  # noqa: E402

from app.core.config import get_settings  # noqa: E402
from app.core.db import connection  # noqa: E402
from app.core.security import load_principal  # noqa: E402
from app.evalkit.metrics import (duplicate_rate, evidence_coverage, ndcg_at_k, percentile, precision_at_k,  # noqa: E402
                                 recall_at_k, reciprocal_rank)
from app.services import search  # noqa: E402
from app.services.embeddings import get_embedder  # noqa: E402
from app.services.selection import SelectionConfig, is_near_duplicate, select  # noqa: E402

K = 5
PREFIXES = ["Zor", "Kel", "Man", "Tav", "Ruk", "Bel", "Sand", "Pir"]
SUFFIXES = ["vex", "dor", "nik", "lan", "mar"]


def fresh_database() -> None:
    with psycopg.connect(ADMIN_URL, autocommit=True) as conn:
        conn.execute(f"DROP DATABASE IF EXISTS {BENCH_DB} WITH (FORCE)")
        conn.execute(f"CREATE DATABASE {BENCH_DB}")


def load_synthetic(owner_id: str, n: int = 40) -> list[dict]:
    """n supply agreements sharing identical boilerplate; only the supplier name and notice period differ.
    The stress case for duplicate handling: near-identical chunks that are NOT interchangeable."""
    from app.ingest.pipeline import create_document, process_document
    names = [a + b for a, b in product(PREFIXES, SUFFIXES)][:n]
    queries = []
    for i, name in enumerate(names):
        days = 31 + i
        text = (f"SUPPLY AGREEMENT\n\nThis Supply Agreement is between {name} Private Limited (\"the Supplier\") and Orion "
                "Retail Limited (\"the Buyer\").\n\n1. Goods. The Supplier shall supply cotton fabric as per purchase orders "
                "issued by the Buyer from time to time.\n\n2. Payment. The Buyer shall pay each invoice within 45 days of the "
                "invoice date. Delayed payments shall carry interest at 18 percent per annum.\n\n3. Delivery. Goods shall be "
                "delivered to the Buyer's warehouse within 21 days of the purchase order. Risk passes on delivery.\n\n"
                "4. Quality. The Buyer may reject defective goods by written notice within 7 days of delivery.\n\n"
                f"5. Termination. Either party may terminate this agreement by giving {days} days' written notice to the other "
                "party.\n\n6. Disputes. Disputes shall be referred to arbitration by a sole arbitrator. The seat of arbitration "
                "shall be Mumbai.\n").encode()
        title = f"Supply agreement with {name}"
        doc = create_document(user_id=owner_id, title=title, filename=f"{name}.txt", data=text, kind="document",
                              visibility="firm", matter_id=None, retain_until=None)
        process_document(doc, f"{name}.txt", text)
        if i % 8 == 0:  # the same file filed twice under another title: a genuine duplicate
            copy_title = f"Filed copy: {name} agreement"
            doc2 = create_document(user_id=owner_id, title=copy_title, filename=f"{name}-copy.txt", data=text,
                                   kind="document", visibility="firm", matter_id=None, retain_until=None)
            process_document(doc2, f"{name}-copy.txt", text)
        if i % 2 == 0:
            queries.append({"id": f"s{i:02d}", "user": "anita@demo.law", "synthetic": True,
                            "question": f"What is the termination notice period in the supply agreement with {name}?",
                            "relevant": [{"title_contains": name, "phrase": f"{days} days' written notice"}]})
    return queries


def chunk_index() -> dict[int, dict]:
    with connection() as conn:
        rows = conn.execute("SELECT c.id, c.text, c.parent_text, d.title FROM chunks c "
                            "JOIN documents d ON d.id = c.document_id WHERE d.status = 'ready'").fetchall()
    norm = lambda t: " ".join(t.lower().split())
    return {r["id"]: {"title": r["title"], "text": norm(r["text"]), "parent": norm(r["parent_text"])} for r in rows}


def relevant_ids(spec_list: list[dict], index: dict) -> tuple[set[int], list[str]]:
    ids, problems = set(), []
    for spec in spec_list:
        hit = {i for i, c in index.items()
               if spec["title_contains"].lower() in c["title"].lower() and " ".join(spec["phrase"].lower().split()) in c["text"]}
        if not hit:
            problems.append(f"no chunk matches {spec}")
        ids |= hit
    return ids, problems


def retrieve_evidence(user, question: str, strategy: dict):
    sc: SelectionConfig = strategy["select"]
    cands = search.retrieve(user, question, mode=strategy.get("mode", "hybrid"), parallel=strategy.get("parallel", False),
                            need_vectors=sc.needs_vectors, current_only=True)
    if not search.confident(cands, question):
        return []
    return select(cands, sc).chosen


def run_strategy(name: str, strategy: dict, answerable: list, unanswerable: list, isolation: list,
                 index: dict, users: dict, reps: int) -> dict:
    dup_cfg = SelectionConfig(dedupe=True)
    rows, latencies, returned = [], [], []
    for q in answerable:
        user = users[q["user"]]
        rel, _ = relevant_ids(q["relevant"], index)
        ev = []
        for rep in range(reps + 1):  # first pass is a warm-up and is not timed
            t = time.perf_counter()
            ev = retrieve_evidence(user, q["question"], strategy)
            if rep:
                latencies.append((time.perf_counter() - t) * 1000)
        ids = [c.chunk_id for c in ev]
        returned.append(len(ids))
        # coverage: share of the needed facts present in the passages the model would read, from the right document
        cov = sum(evidence_coverage([index[i]["parent"] for i in ids if spec["title_contains"].lower() in index[i]["title"].lower()],
                                    [spec["phrase"]]) for spec in q["relevant"]) / len(q["relevant"])
        rows.append({
            "recall": recall_at_k(ids, rel, K), "recall_all": recall_at_k(ids, rel, max(len(ids), 1)),
            "precision": precision_at_k(ids, rel, max(len(ids), 1)),
            "mrr": reciprocal_rank(ids, rel), "ndcg": ndcg_at_k(ids, {i: 1 for i in rel}, K),
            "coverage": cov,
            "dup": duplicate_rate(ev, lambda a, b: is_near_duplicate(a, b, dup_cfg))})
    mean = lambda key: sum(r[key] for r in rows) / len(rows) if rows else 0.0
    zero_ok = [not retrieve_evidence(users[q["user"]], q["question"], strategy) for q in unanswerable]
    leaks = 0
    for q in isolation:
        ev = retrieve_evidence(users[q["user"]], q["question"], strategy)
        leaks += sum(1 for c in ev if any(f.lower() in c.title.lower() for f in q["forbidden_titles"]))
    return {"strategy": name, "queries": len(rows), "recall@5": mean("recall"), "recall@ret": mean("recall_all"), "precision@ret": mean("precision"),
            "mrr": mean("mrr"), "ndcg@5": mean("ndcg"), "coverage": mean("coverage"), "dup_rate": mean("dup"),
            "mean_returned": sum(returned) / len(returned) if returned else 0.0,
            "zero_result_correct": sum(zero_ok) / len(zero_ok) if zero_ok else None, "isolation_leaks": leaks,
            "p50_ms": percentile(latencies, 50), "p95_ms": percentile(latencies, 95), "p99_ms": percentile(latencies, 99),
            "calls": len(latencies)}


def strategies(sweep: bool) -> dict[str, dict]:
    fixed = SelectionConfig(k=K)
    out = {
        "dense only": {"mode": "dense", "select": fixed},
        "lexical only": {"mode": "lexical", "select": fixed},
        "hybrid, sequential (baseline)": {"select": fixed},
        "hybrid, parallel queries": {"select": fixed, "parallel": True},
        "hybrid + adaptive K": {"select": SelectionConfig(mode="adaptive", k=K)},
        "hybrid + MMR 0.7": {"select": SelectionConfig(k=K, mmr_lambda=0.7)},
        "hybrid + near-dup suppression": {"select": SelectionConfig(k=K, dedupe=True)},
        "hybrid + adaptive + MMR + dedupe": {"select": SelectionConfig(mode="adaptive", k=K, mmr_lambda=0.7, dedupe=True)},
    }
    if sweep:
        for f in (0.3, 0.5, 0.7, 0.9):
            out[f"sweep: adaptive floor {f}"] = {"select": SelectionConfig(mode="adaptive", k=K, adaptive_floor=f)}
        for lam in (0.3, 0.5, 0.7, 0.9):
            out[f"sweep: MMR lambda {lam}"] = {"select": SelectionConfig(k=K, mmr_lambda=lam)}
    return out


def table(results: list[dict]) -> str:
    head = ("| strategy | recall@5 | recall@ret | precision@ret | MRR | nDCG@5 | coverage | dup rate | avg returned | zero-result ok | leaks | p50 ms | p95 ms | p99 ms |\n"
            "|---|---|---|---|---|---|---|---|---|---|---|---|---|---|\n")
    f = lambda v: "n/a" if v is None else f"{v:.2f}"
    return head + "\n".join(
        f"| {r['strategy']} | {f(r['recall@5'])} | {f(r['recall@ret'])} | {f(r['precision@ret'])} | {f(r['mrr'])} | {f(r['ndcg@5'])} | {f(r['coverage'])} "
        f"| {f(r['dup_rate'])} | {r['mean_returned']:.1f} | {f(r['zero_result_correct'])} | {r['isolation_leaks']} "
        f"| {r['p50_ms']:.1f} | {r['p95_ms']:.1f} | {r['p99_ms']:.1f} |" for r in results)


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--reps", type=int, default=10)
    ap.add_argument("--sweep", action="store_true", help="also sweep adaptive floor and MMR lambda (calibration)")
    ap.add_argument("--synthetic", type=int, default=40, help="size of the synthetic duplicate-heavy corpus")
    args = ap.parse_args()

    fresh_database()
    from app.seed import seed
    ids = seed(verbose=False)
    gold = json.loads((ROOT / "datasets" / "legal_gold.json").read_text())
    stress = load_synthetic(ids["anita@demo.law"], args.synthetic)
    with connection() as conn:  # fix planner statistics so exact-vs-index plan choice cannot change mid-run
        for t in ("chunks", "documents"):
            conn.execute(f"ALTER TABLE {t} SET (autovacuum_enabled = false)")  # no background re-analyze mid-run
            conn.execute(f"ANALYZE {t}")
    index = chunk_index()
    users = {e: load_principal(ids[e]) for e in ids if "@" in e}

    problems = [f"{q['id']}: {p}" for q in gold["queries"] + stress for p in relevant_ids(q["relevant"], index)[1]]
    if problems:
        print("GOLD VALIDATION FAILED:\n  " + "\n  ".join(problems))
        return 1

    s = get_settings()
    report = {"date": date.today().isoformat(), "embedder": f"{s.embed_provider} dim={s.embed_dim}",
              "reranker": "none" if not s.onnx_reranker_dir else s.onnx_reranker_dir, "reps": args.reps,
              "corpus": {"chunks_total": len(index), "demo_queries": len(gold["queries"]),
                         "synthetic_docs": args.synthetic, "synthetic_queries": len(stress)},
              "demo": [], "synthetic": []}
    embed_ms = []
    for q in gold["queries"][:5]:
        t = time.perf_counter()
        get_embedder().embed([q["question"]])
        embed_ms.append((time.perf_counter() - t) * 1000)
    report["embedding_ms_per_query"] = sum(embed_ms) / len(embed_ms)

    for name, strat in strategies(args.sweep).items():
        report["demo"].append(run_strategy(name, strat, gold["queries"], gold["unanswerable"], gold["isolation"],
                                           index, users, args.reps))
        report["synthetic"].append(run_strategy(name, strat, stress, [], [], index, users, args.reps))
        print(f"done: {name}", file=sys.stderr)
    # Repeatability self-check: the baseline, measured again after everything else, must give identical quality.
    base_name = "hybrid, sequential (baseline)"
    again = run_strategy(base_name, strategies(False)[base_name], gold["queries"], gold["unanswerable"], gold["isolation"],
                         index, users, 1)
    first = next(r for r in report["demo"] if r["strategy"] == base_name)
    qkeys = ("recall@5", "recall@ret", "precision@ret", "mrr", "ndcg@5", "coverage", "mean_returned")
    report["repeatable"] = all(abs(first[k] - again[k]) < 1e-9 for k in qkeys)
    report["peak_rss_mb"] = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 1024

    md = (f"# Retrieval benchmark, {report['date']}\n\n"
          f"Embedder: `{report['embedder']}`. Reranker: {report['reranker']}. Timed calls per query: {args.reps} (after 1 warm-up). "
          f"Embedding alone: {report['embedding_ms_per_query']:.2f} ms/query. Peak RSS of the benchmark process: {report['peak_rss_mb']:.0f} MB. "
          f"Repeatability self-check (baseline re-measured at the end): {'PASS' if report['repeatable'] else 'FAIL, treat small differences as noise'}.\n\n"
          f"## Demo corpus ({len(gold['queries'])} answerable, {len(gold['unanswerable'])} unanswerable, {len(gold['isolation'])} isolation probes)\n\n"
          + table(report["demo"]) + f"\n\n## Synthetic duplicate-heavy corpus ({args.synthetic} near-identical agreements plus filed copies of every 8th, {len(stress)} queries; recall counts a folded copy as missed, so read coverage and dup rate for suppression)\n\n"
          + table(report["synthetic"]) + "\n")
    (ROOT / "reports").mkdir(exist_ok=True)
    (ROOT / "reports" / "phase2_bench.json").write_text(json.dumps(report, indent=2))
    (ROOT / "reports" / "phase2_bench.md").write_text(md)
    print(md)
    return 0


if __name__ == "__main__":
    sys.exit(main())
