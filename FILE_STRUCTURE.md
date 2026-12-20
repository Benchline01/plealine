# Plealine File Structure

Complete guide to the monorepo.

```text
plealine/
├── .dockerignore              # Excludes .git, .env, caches, and data from Docker builds (allows api/models/reranker_onnx/)
├── .env                       # Local secrets & runtime configuration (gitignored; never committed)
├── .env.example               # Shareable template of required environment variables
├── .gitignore                 # Ignores .venv, node_modules, .next, data/, models/, and .env
├── FILE_STRUCTURE.md          # This file-by-file repository map
├── README.md                  # Product overview, architecture, permissions, and quick start
├── SETUP.md                   # Environment setup, key handling, and daily Docker commands
├── docker-compose.yml         # Orchestrates db (pgvector), ollama, voice, api, and web services
├── handoff.md                 # Developer handoff summary, demo accounts, and common commands
├── log.md                     # Chronological log of the merge, ONNX setup, and verification
│
├── api/                       # Unified FastAPI backend (permissions, custody, archive, and RAG engine)
│   ├── Dockerfile             # Python 3.12 container image; copies app/, models/, and samples/
│   ├── requirements.txt       # FastAPI, psycopg, pgvector, httpx, onnxruntime, transformers, etc.
│   ├── models/                # Local model weights (gitignored)
│   │   └── reranker_onnx/
│   │       └── model.onnx     # Exported cross-encoder/ms-marco-MiniLM-L-6-v2 ONNX reranker
│   ├── app/
│   │   ├── main.py            # FastAPI entrypoint, startup migrations, CORS, and /v1/health
│   │   ├── seed.py            # Seeds fictional demo users, matters, documents, and call transcript
│   │   ├── core/
│   │   │   ├── access.py      # Role-based and matter-level SQL access control (access_clause)
│   │   │   ├── audit.py       # Immutable audit-event recording
│   │   │   ├── config.py      # Pydantic settings (FM_* env vars)
│   │   │   ├── db.py          # PostgreSQL connection pool and SQL migration runner
│   │   │   └── security.py    # Password hashing, JWT tokens, and current_user dependency
│   │   ├── ingest/
│   │   │   ├── chunker.py     # Splits documents and transcripts into parent/child chunks
│   │   │   ├── parsers.py     # Extracts text from PDF, DOCX, TXT, and audio/transcript formats
│   │   │   ├── pipeline.py    # Orchestrates parsing, chunking, embedding, and DB indexing
│   │   │   └── transcript.py  # Speaker-turn windowing and timestamp formatting
│   │   ├── evalkit/           # Retrieval/latency metrics (recall, MRR, nDCG, percentiles)
│   │   ├── engine/            # Capability registry, policy engine, evidence schema, pipelines, orchestrator (see docs/ARCHITECTURE.md)
│   │   ├── migrations/
│   │   │   ├── 001_init.sql   # Core schema: users, matters, documents, chunks (pgvector), audit
│   │   │   └── 002_custody.sql# Custody ledger, file hashes, and tamper-detection triggers
│   │   ├── routes/
│   │   │   ├── admin.py       # User and matter administration endpoints
│   │   │   ├── query.py       # /v1/query (orchestrated evidence) and /v1/capabilities
│   │   │   ├── ask.py         # /v1/ask and /v1/ask/voice (supports optional session_id)
│   │   │   ├── audit_routes.py# Audit log viewing and CSV export
│   │   │   ├── auth.py        # Login and session endpoints
│   │   │   ├── documents.py   # Upload, list, version, and delete documents
│   │   │   ├── integrity.py   # Hash verification and received-copy comparison
│   │   │   └── speakers.py    # Voice enrollment and speaker management
│   │   └── services/
│   │       ├── archive.py     # Fernet-encrypted file archive with per-firm de-duplication
│   │       ├── embeddings.py  # Embedding clients (Ollama bge-m3, sentence-transformers, or hash)
│   │       ├── guardrails.py  # Prompt-injection, homoglyph, leetspeak, and Base64 input filter
│   │       ├── inspect.py     # PDF/Word metadata inspection and warning flags
│   │       ├── ledger.py      # HMAC-sealed custody ledger records
│   │       ├── llm.py         # Grounded answer writers (Groq/OpenAI, Ollama, extractive) + complete_text()
│   │       ├── memory.py      # User- and session-scoped sliding-window conversation memory
│   │       ├── rephraser.py   # Conversational filler stripping & multi-turn follow-up condensation
│   │       ├── reranker.py    # Local CPU ONNX cross-encoder reranker (OnnxReranker)
│   │       ├── search.py      # Permission-filtered multi-variant RRF hybrid search + confidence gate
│   │       ├── textutil.py    # Shared tokenization and sentence helpers
│   │       └── voice_client.py# HTTP client calling the internal voice container
│   └── tests/
│       ├── conftest.py        # Pytest fixtures and test configuration
│       ├── test_api.py        # End-to-end API workflow and permission tests
│       ├── test_engine.py     # Registry, policy, orchestrator and /v1/query tests
│       ├── test_integrity.py  # Custody ledger and file-integrity tests
│       ├── test_rag_enhancements.py # Guardrails, rephraser, memory, and follow-up condensation tests
│       ├── test_units.py      # Core unit tests
│       └── test_voice_answers.py # Voice Q&A integration tests
│
├── voice/                     # Local speech-processing microservice (port 8100)
│   ├── Dockerfile             # Voice service container
│   ├── requirements.txt       # Faster-Whisper, SpeechBrain, FastAPI, numpy
│   ├── app/
│   │   ├── main.py            # /v1/health, /v1/transcribe, /v1/process, and /v1/embed
│   │   ├── engines.py         # Loads Whisper and SpeechBrain models
│   │   └── diarize.py         # Speaker clustering and enrolled-speaker matching
│   └── tests/
│       └── test_voice.py      # Unit tests for voice endpoints
│
├── web/                       # Next.js / React / TypeScript frontend (port 3000)
│   ├── Dockerfile             # Standalone Next.js production container
│   ├── package.json           # Frontend dependencies and scripts
│   ├── package-lock.json      # Locked npm dependency tree
│   ├── next.config.mjs        # Next.js standalone build config
│   ├── tsconfig.json          # TypeScript compiler config
│   ├── app/
│   │   ├── layout.tsx         # Shared root layout
│   │   ├── globals.css        # Global styles
│   │   ├── page.tsx           # Ask screen (text & voice Q&A, citations, ReadAloud)
│   │   ├── login/page.tsx     # Sign-in screen
│   │   ├── library/page.tsx   # Documents and call recordings management
│   │   ├── admin/page.tsx     # Users and matters administration
│   │   └── audit/page.tsx     # Audit history and CSV export
│   ├── components/
│   │   ├── Citations.tsx      # Numbered source citation cards and viewer
│   │   ├── FileDetails.tsx    # Document provenance and metadata inspection modal
│   │   ├── Mark.tsx           # Highlighting helper
│   │   ├── ReadAloud.tsx      # Browser speechSynthesis playback for answers
│   │   ├── Recorder.tsx       # Microphone audio recorder for voice questions
│   │   ├── Shell.tsx          # Navigation shell and auth guard
│   │   └── VerifyCopy.tsx     # Received-copy hash verification UI
│   └── lib/
│       ├── api.ts             # Typed API client for all backend endpoints
│       └── ui.ts              # Shared UI formatting helpers
│
├── eval/                      # bench.py + datasets/legal_gold.json + reports/ + probes/ (current); run_eval.py, evaluator.py, calibrate_threshold.py are legacy and cannot run in this repo
│   ├── evaluator.py           # Retrieval & generation evaluation runner
│   ├── calibrate_threshold.py # Confidence threshold calibration script
│   ├── run_eval.py            # CLI entrypoint for evaluation runs
│   └── datasets/
│       ├── benchmark_dataset.json
│       └── calibration_dataset.json
│
└── samples/
    └── docs/                  # Fictional demo documents & call transcript for app.seed
        ├── firm_leave_policy.txt
        ├── hr_disciplinary_procedure.txt
        ├── kapoor_legal_notice.txt
        ├── kapoor_supply_agreement.txt
        ├── mehta_client_call.transcript.json
        ├── mehta_court_order.txt
        └── mehta_leave_and_licence.txt
```
