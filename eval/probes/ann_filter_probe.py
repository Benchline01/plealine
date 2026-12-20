"""Probe: does permission filtering after an approximate (HNSW) vector scan hide entitled evidence?

Builds 150 HR-only documents near the query and 3 firm-wide documents, then asks as a clerk who can see only the
latter, forcing the index plan that a large table would use. Run from the repo root: PYTHONPATH=api python eval/probes/ann_filter_probe.py
Observed on pgvector 0.6.0: ef_search=40 returns 0 vector rows, ef_search=400 returns all 14 entitled rows.
"""
import sys, json
sys.path.insert(0, "eval"); sys.path.insert(0, "api")
import bench
from app.seed import seed
from app.core.security import load_principal
from app.core.db import connection
from app.ingest.pipeline import create_document, process_document
from app.services import search
bench.fresh_database()
ids = seed(verbose=False)
anita = ids["anita@demo.law"]
# 150 HR-only documents about notice periods (close to the query), 3 firm-wide documents the clerk CAN see.
for i in range(150):
    t = f"Staff contract variant {i}. The notice period for termination of staff employment is {30+i} days written notice."
    d = create_document(user_id=anita, title=f"HR contract {i}", filename=f"h{i}.txt", data=t.encode(), kind="document", visibility="hr", matter_id=None)
    process_document(d, f"h{i}.txt", t.encode())
for i in range(3):
    t = f"Office guide {i}. Staff may request a termination of an equipment loan by returning the device; notice is not required."
    d = create_document(user_id=anita, title=f"Office guide {i}", filename=f"o{i}.txt", data=t.encode(), kind="document", visibility="firm", matter_id=None)
    process_document(d, f"o{i}.txt", t.encode())
with connection() as c:
    c.execute("ANALYZE chunks"); c.execute("ANALYZE documents")
    print("hnsw.ef_search =", c.execute("SHOW hnsw.ef_search").fetchone())
    print("pgvector", c.execute("SELECT extversion FROM pg_extension WHERE extname='vector'").fetchone())
clerk = load_principal(ids["meena@demo.law"])
q = "What is the notice period for termination of staff employment?"
for mode in ("dense", "lexical", "hybrid"):
    r = search.retrieve(clerk, q, mode=mode, current_only=True)
    print(mode, "->", len(r), "results for a user who can see 3 firm docs:", sorted({c.title for c in r}))
# ground truth: exact scan (what the user is entitled to see) using the same SQL with the index disabled
with connection() as c:
    c.execute("SET enable_indexscan = off")
    from app.core.access import access_clause
    clause, params = access_clause(clerk)
    n = c.execute(f"SELECT count(*) AS n FROM chunks ch JOIN documents d ON d.id = ch.document_id WHERE {clause}", params).fetchone()["n"]
    print("chunks this user is entitled to search:", n)
    c.execute("SET enable_indexscan = on")
    e = c.execute("EXPLAIN SELECT ch.id FROM chunks ch JOIN documents d ON d.id=ch.document_id WHERE " + clause + " ORDER BY ch.embedding <=> (SELECT embedding FROM chunks LIMIT 1) LIMIT 30", params).fetchall()
    print("\n".join(x["QUERY PLAN"] for x in e[:6]))

print("\n--- forcing the index plan (what a larger table would trigger) ---")
from app.services.embeddings import get_embedder
qvec = str(get_embedder().embed([q])[0])
with connection() as c:
    c.execute("SET enable_seqscan = off")
    c.execute("SET enable_sort = off")
    sql = ("SELECT ch.id FROM chunks ch JOIN documents d ON d.id = ch.document_id WHERE " + clause +
           " ORDER BY ch.embedding <=> %(qvec)s::vector LIMIT 30")
    for ef in (40, 400):
        c.execute(f"SET hnsw.ef_search = {ef}")
        rows = c.execute(sql, {**params, "qvec": qvec}).fetchall()
        plan = c.execute("EXPLAIN " + sql, {**params, "qvec": qvec}).fetchall()
        uses = any("chunks_embedding_idx" in x["QUERY PLAN"] for x in plan)
        print(f"ef_search={ef}: index used={uses}, rows returned={len(rows)} of 14 entitled")
