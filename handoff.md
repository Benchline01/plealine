# Plealine Developer Handoff

## Overview

`plealine` is the unified monorepo combining `firm-memory` (Next.js frontend, FastAPI backend, SQL-level RBAC/matter permissions, encrypted archive, custody ledger, audit logs, Whisper/SpeechBrain voice service) with `RAG-pipeline copy`'s RAG enhancements (guardrails, conversational rephrasing, multi-turn session memory, multi-variant RRF retrieval, ONNX cross-encoder reranking, and evaluation suite).

## Repository Layout

- `web/` — Next.js / React / TypeScript frontend (`http://localhost:3000`)
- `api/` — FastAPI backend (`http://localhost:8000`, docs at `/docs`)
  - `app/services/search.py` — Permission-filtered (`access_clause`) multi-variant hybrid search + ONNX reranking + confidence gate
  - `app/services/reranker.py` — `OnnxReranker` (`api/models/reranker_onnx/model.onnx`, `cross-encoder/ms-marco-MiniLM-L-6-v2`)
  - `app/services/guardrails.py` — Prompt-injection / homoglyph / leetspeak / Base64 input safety check
  - `app/services/rephraser.py` — Conversational filler stripping & multi-turn follow-up condensation
  - `app/services/memory.py` — Per-user, per-session sliding-window conversation memory (`session_id`)
  - `app/services/llm.py` — Grounded answer writer (`openai/gpt-oss-120b` via Groq, Ollama, or offline `extractive`)
- `voice/` — Local Whisper STT + SpeechBrain speaker diarization (`http://localhost:8100`)
- `eval/` — RAG evaluation & threshold calibration scripts/datasets
- `samples/` — Fictional demo documents and call transcript for seeding

## Key Configuration (`.env` / `docker-compose.yml`)

- `FM_LLM_PROVIDER=openai`, `FM_LLM_MODEL=openai/gpt-oss-120b`, `FM_OPENAI_BASE_URL=https://api.groq.com/openai/v1`
- `FM_EMBED_MODEL=bge-m3`, `FM_EMBED_DIM=1024`
- `FM_ONNX_RERANKER_DIR=/srv/api/models/reranker_onnx`, `FM_RERANKER_MIN_SCORE=-3.5`
- `FM_GUARDRAILS_ENABLED=true`, `FM_REPHRASER_ENABLED=true` (defaults in `config.py`)

## Common Commands

```bash
# Start / rebuild stack
docker compose up -d --build

# Pull embedding model (first time)
docker compose exec ollama ollama pull bge-m3

# Seed demo accounts & documents
docker compose exec api python -m app.seed

# Check status / logs
docker compose ps
docker compose logs --tail=100 api

# Run RAG unit tests locally (using Python with dependencies)
cd api && python -m unittest tests.test_rag_enhancements -v
```

## Demo Accounts (Password: `demo-password-123`)

- `anita@demo.law` (Partner — broad access)
- `priya@demo.law` (Associate — Mehta matter)
- `rohan@demo.law` (Associate — Kapoor matter)
- `meena@demo.law` (Clerk)
- `kavita@demo.law` (HR)
- `admin@demo.law` (Admin)

## Important Notes

- `/Users/atharva/RAG-pipeline` (the original main RAG folder) was never modified.
- Changes in `/Users/atharva/plealine` are currently uncommitted so you can review before committing/pushing to `https://github.com/Benchline01/plealine`.
