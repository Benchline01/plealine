# Retrieval benchmark, 2026-12-19

Embedder: `hash dim=512`. Reranker: none. Timed calls per query: 10 (after 1 warm-up). Embedding alone: 0.11 ms/query. Peak RSS of the benchmark process: 87 MB. Repeatability self-check (baseline re-measured at the end): PASS.

## Demo corpus (14 answerable, 3 unanswerable, 3 isolation probes)

| strategy | recall@5 | recall@ret | precision@ret | MRR | nDCG@5 | coverage | dup rate | avg returned | zero-result ok | leaks | p50 ms | p95 ms | p99 ms |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| dense only | 0.30 | 0.30 | 0.14 | 0.43 | 0.38 | 0.43 | 0.03 | 2.1 | 1.00 | 0 | 3.6 | 4.8 | 6.2 |
| lexical only | 0.22 | 0.22 | 0.18 | 0.36 | 0.30 | 0.36 | 0.01 | 1.4 | 1.00 | 0 | 3.2 | 14.6 | 16.5 |
| hybrid, sequential (baseline) | 0.65 | 0.65 | 0.21 | 0.82 | 0.73 | 0.93 | 0.07 | 4.6 | 1.00 | 0 | 3.1 | 6.9 | 7.0 |
| hybrid, parallel queries | 0.65 | 0.65 | 0.21 | 0.82 | 0.73 | 0.93 | 0.07 | 4.6 | 1.00 | 0 | 3.1 | 6.8 | 7.0 |
| hybrid + adaptive K | 0.65 | 0.66 | 0.28 | 0.82 | 0.73 | 0.93 | 0.04 | 4.9 | 1.00 | 0 | 2.3 | 6.5 | 6.6 |
| hybrid + MMR 0.7 | 0.65 | 0.65 | 0.21 | 0.82 | 0.73 | 0.93 | 0.04 | 4.6 | 1.00 | 0 | 6.6 | 10.6 | 10.9 |
| hybrid + near-dup suppression | 0.65 | 0.65 | 0.23 | 0.82 | 0.74 | 0.93 | 0.00 | 4.6 | 1.00 | 0 | 11.8 | 18.1 | 19.5 |
| hybrid + adaptive + MMR + dedupe | 0.65 | 0.66 | 0.29 | 0.82 | 0.74 | 0.93 | 0.00 | 4.9 | 1.00 | 0 | 13.4 | 22.3 | 25.0 |
| sweep: adaptive floor 0.3 | 0.65 | 0.66 | 0.16 | 0.82 | 0.73 | 0.93 | 0.07 | 7.4 | 1.00 | 0 | 2.9 | 7.1 | 8.5 |
| sweep: adaptive floor 0.5 | 0.65 | 0.66 | 0.28 | 0.82 | 0.73 | 0.93 | 0.04 | 4.9 | 1.00 | 0 | 3.6 | 6.8 | 6.9 |
| sweep: adaptive floor 0.7 | 0.65 | 0.66 | 0.28 | 0.82 | 0.73 | 0.93 | 0.04 | 4.9 | 1.00 | 0 | 3.1 | 6.9 | 7.0 |
| sweep: adaptive floor 0.9 | 0.65 | 0.65 | 0.41 | 0.82 | 0.71 | 0.93 | 0.01 | 2.3 | 1.00 | 0 | 4.1 | 8.1 | 9.2 |
| sweep: MMR lambda 0.3 | 0.65 | 0.65 | 0.23 | 0.82 | 0.74 | 0.93 | 0.01 | 4.6 | 1.00 | 0 | 7.8 | 12.2 | 14.1 |
| sweep: MMR lambda 0.5 | 0.65 | 0.65 | 0.23 | 0.82 | 0.74 | 0.93 | 0.01 | 4.6 | 1.00 | 0 | 7.3 | 13.6 | 16.1 |
| sweep: MMR lambda 0.7 | 0.65 | 0.65 | 0.21 | 0.82 | 0.73 | 0.93 | 0.04 | 4.6 | 1.00 | 0 | 6.6 | 10.7 | 11.0 |
| sweep: MMR lambda 0.9 | 0.65 | 0.65 | 0.21 | 0.82 | 0.73 | 0.93 | 0.04 | 4.6 | 1.00 | 0 | 7.0 | 10.9 | 11.1 |

## Synthetic duplicate-heavy corpus (40 near-identical agreements plus filed copies of every 8th, 20 queries; recall counts a folded copy as missed, so read coverage and dup rate for suppression)

| strategy | recall@5 | recall@ret | precision@ret | MRR | nDCG@5 | coverage | dup rate | avg returned | zero-result ok | leaks | p50 ms | p95 ms | p99 ms |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| dense only | 0.15 | 0.15 | 0.03 | 0.05 | 0.08 | 0.20 | 0.00 | 5.0 | n/a | 0 | 3.6 | 4.6 | 4.8 |
| lexical only | 0.00 | 0.00 | 0.00 | 0.00 | 0.00 | 1.00 | 0.05 | 5.0 | n/a | 0 | 4.7 | 6.2 | 6.3 |
| hybrid, sequential (baseline) | 0.00 | 0.00 | 0.00 | 0.00 | 0.00 | 0.05 | 0.20 | 5.0 | n/a | 0 | 4.7 | 7.0 | 7.3 |
| hybrid, parallel queries | 0.00 | 0.00 | 0.00 | 0.00 | 0.00 | 0.05 | 0.20 | 5.0 | n/a | 0 | 5.1 | 5.3 | 5.9 |
| hybrid + adaptive K | 0.00 | 0.05 | 0.01 | 0.01 | 0.00 | 0.10 | 0.12 | 8.0 | n/a | 0 | 4.7 | 4.9 | 5.2 |
| hybrid + MMR 0.7 | 0.00 | 0.00 | 0.00 | 0.00 | 0.00 | 0.05 | 0.20 | 5.0 | n/a | 0 | 9.6 | 16.0 | 17.4 |
| hybrid + near-dup suppression | 0.00 | 0.00 | 0.00 | 0.00 | 0.00 | 0.05 | 0.00 | 5.0 | n/a | 0 | 16.8 | 18.9 | 20.4 |
| hybrid + adaptive + MMR + dedupe | 0.00 | 0.05 | 0.01 | 0.01 | 0.00 | 0.10 | 0.00 | 8.0 | n/a | 0 | 10.8 | 19.1 | 20.7 |
| sweep: adaptive floor 0.3 | 0.00 | 0.05 | 0.01 | 0.01 | 0.00 | 0.10 | 0.12 | 8.0 | n/a | 0 | 5.0 | 5.3 | 5.6 |
| sweep: adaptive floor 0.5 | 0.00 | 0.05 | 0.01 | 0.01 | 0.00 | 0.10 | 0.12 | 8.0 | n/a | 0 | 5.0 | 5.6 | 6.3 |
| sweep: adaptive floor 0.7 | 0.00 | 0.05 | 0.01 | 0.01 | 0.00 | 0.10 | 0.12 | 8.0 | n/a | 0 | 5.9 | 8.5 | 9.5 |
| sweep: adaptive floor 0.9 | 0.00 | 0.00 | 0.00 | 0.00 | 0.00 | 0.05 | 0.01 | 2.1 | n/a | 0 | 4.7 | 6.6 | 6.9 |
| sweep: MMR lambda 0.3 | 0.00 | 0.00 | 0.00 | 0.00 | 0.00 | 0.70 | 0.00 | 5.0 | n/a | 0 | 12.9 | 19.9 | 20.9 |
| sweep: MMR lambda 0.5 | 0.00 | 0.00 | 0.00 | 0.00 | 0.00 | 0.05 | 0.00 | 5.0 | n/a | 0 | 10.4 | 23.0 | 24.0 |
| sweep: MMR lambda 0.7 | 0.00 | 0.00 | 0.00 | 0.00 | 0.00 | 0.05 | 0.20 | 5.0 | n/a | 0 | 9.9 | 15.5 | 17.3 |
| sweep: MMR lambda 0.9 | 0.00 | 0.00 | 0.00 | 0.00 | 0.00 | 0.05 | 0.20 | 5.0 | n/a | 0 | 9.4 | 9.8 | 10.7 |
