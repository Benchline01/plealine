# Plealine Build & Merge Log

Date: 2026-12-16
Repository: `https://github.com/Benchline01/plealine` (local path: `/Users/atharva/plealine`)
Git status: Uncommitted working tree (per user instruction, no commits or pushes made)

## Chronological Summary of Work Done

1. **Pre-merge Verification (Option B Check)**
   - Verified existing wiring between `firm-memory` and `RAG-pipeline copy` (Groq `openai/gpt-oss-120b` answering, Whisper STT on `127.0.0.1:8100`, `ReadAloud.tsx` browser TTS).
   - Verified `/Users/atharva/RAG-pipeline` (main) was untouched and clean.

2. **Monorepo Creation (`/Users/atharva/plealine`)**
   - Cloned `https://github.com/Benchline01/plealine` to `/Users/atharva/plealine`.
   - Seeded base structure from `firm-memory`: `web/`, `api/`, `voice/`, `samples/`, `docker-compose.yml`, `.env`, `.env.example`, `.gitignore`, `.dockerignore`, `README.md`, `SETUP.md`.
   - Preserved `ReadAloud.tsx` (TTS) unchanged.

3. **RAG Intelligence, Guardrails, Memory & Evaluation Ported from `RAG-pipeline copy`**
   - Added `api/app/services/guardrails.py` (`check_input_safety` for prompt-injection, homoglyph, leetspeak, and Base64 payload detection) and wired into `search.ask()`.
   - Added `api/app/services/rephraser.py` (`strip_conversational_frames`, `needs_condensation`, `condense_with_history`, `query_variants_for`).
   - Added `api/app/services/memory.py` (`ConversationMemory`, `get_session_memory` scoped by `(user_id, session_id)` with sliding-window turn buffer) and wired optional `session_id` into `api/app/routes/ask.py` (`/v1/ask` and `/v1/ask/voice`) and `search.ask()`.
   - Added `complete_text()` to `api/app/services/llm.py` for contextual follow-up condensation.
   - Upgraded `search.retrieve()` in `api/app/services/search.py` to run multi-variant RRF hybrid search (`pgvector` + Postgres full-text) inside `access_clause`-filtered SQL.
   - Copied `RAG-pipeline copy/evaluation/` to `eval/`.
   - Added unit tests in `api/tests/test_rag_enhancements.py` (5/5 passing).

4. **ONNX Cross-Encoder Reranker Setup**
   - Copied `model.onnx` (`cross-encoder/ms-marco-MiniLM-L-6-v2`) to `api/models/reranker_onnx/model.onnx`.
   - Added `api/app/services/reranker.py` (`OnnxReranker` using `onnxruntime` CPU inference + `token_type_ids` handling).
   - Added `onnxruntime>=1.19` and `transformers>=4.44` to `api/requirements.txt`.
   - Updated `api/Dockerfile`, `.dockerignore`, `docker-compose.yml`, `.env`, and `.env.example` with `FM_ONNX_RERANKER_DIR=/srv/api/models/reranker_onnx`, `FM_RERANKER_MIN_SCORE=-3.5`, and `HF_HOME=/srv/data/hf_cache`.
   - Verified live ONNX inference (`+4.64` relevant vs `-11.32` irrelevant).

5. **Workspace Cleanup & Live Docker Verification**
   - Stopped `firm-memory` Docker stack and safely reverted uncommitted Option B changes in `firm-memory` and `RAG-pipeline copy` (preserving `.env` in both).
   - Built and started all 5 `plealine` Docker containers (`db`, `ollama`, `voice`, `api`, `web`).
   - Pulled `bge-m3` in `ollama` and seeded 6 demo users, 2 matters, and 7 documents (`python -m app.seed`).
   - Verified `GET /v1/health` (API `8000` + Voice `8100`), `GET http://127.0.0.1:3000` (`200`), multi-turn `POST /v1/ask` with `session_id` (Turn 1 + Turn 2 both `200`, `refused=False`, `citations=1`), and prompt-injection guardrail refusal (`reason=prompt_injection`).
