# Local setup and code map

Firm Memory is a private document and call assistant for a professional firm. Each deployment has its own database and encrypted archive. Users log in, upload documents or recordings, and ask questions with source citations. Roles and matter membership control which sources can be searched.

## Configuration and credentials

Docker Compose reads the root `.env` and passes selected variables to the containers. The web API URL is baked into the frontend at build time, so changing it requires rebuilding `web`.

| Variable | Purpose |
|---|---|
| `FM_SECRET_KEY` | Signs login tokens |
| `FM_LEDGER_KEY` | Signs the custody ledger; keep stable to verify existing records |
| `FM_DB_PASSWORD` | PostgreSQL password; use URL-safe characters because Compose puts it in a database URL |
| `FM_ARCHIVE_KEY` | Fernet encryption key for stored files; losing it makes the archive unreadable |
| `FM_FIRM_NAME` | Firm name shown in the app |
| `FM_WEB_ORIGIN` | Allowed browser origin, default `http://localhost:3000` |
| `FM_API_PUBLIC_URL` | Browser-facing API address, default `http://localhost:8000` |
| `FM_EMBED_MODEL`, `FM_EMBED_DIM` | Default `bge-m3`, 1024 dimensions; database schema fixes the dimension on first migration |
| `FM_LLM_MODEL` | `openai/gpt-oss-120b`, matching the RAG copy |
| `FM_LLM_PROVIDER` | `openai` selects the existing OpenAI-compatible client for Groq |
| `FM_OPENAI_BASE_URL` | `https://api.groq.com/openai/v1` |
| `FM_OPENAI_API_KEY` | Private Groq key, passed only to the API container |
| `VOICE_WHISPER_MODEL` | Default `small`, downloaded on first transcription |
| `VOICE_DEVICE`, `VOICE_COMPUTE_TYPE` | Default `cpu`, `int8` |

Groq answering requires a Groq API key. The local setup reuses the key from the RAG copy without printing it or committing it. Questions and permitted source passages go to Groq. Whisper transcription, SpeechBrain speaker recognition, and Ollama embeddings run locally. Spoken answer playback uses an installed English browser/system voice and needs no TTS key. Internet access is needed for installation, initial model downloads, and Groq requests.

Keep `.env` private and back it up securely alongside database and archive backups. It is ignored by Git and excluded from Docker build contexts. Do not replace existing encryption or ledger keys during routine restarts. Changing the password in `.env` does not change the password of an already initialized PostgreSQL volume.

## Running the stack

From the repository root, after `.env` is filled:

```bash
docker compose config --quiet
docker compose up -d --build
docker compose exec api python -m app.seed --accounts-only  # login works before model downloads
docker compose exec ollama ollama pull bge-m3
docker compose exec api python -m app.seed
```

The seed command creates fictional demo users and documents. Pull the embedding model before seeding. It resumes existing demo setup, skips ready sample documents, and retries unfinished ones. Non-demo databases are left unchanged.

- App: http://localhost:3000
- API documentation: http://localhost:8000/docs
- API/database health: http://localhost:8000/v1/health
- Demo partner: `anita@demo.law`, password `demo-password-123`
- Demo administrator: `admin@demo.law`, same password

Ports are bound to this computer only. PostgreSQL and Ollama have no host ports. Voice is also published on `127.0.0.1:8100` for the RAG copy; it remains an internal service, not a public API. Ollama supplies embeddings; Groq supplies answers.

```bash
docker compose ps                  # service status
docker compose logs --tail=100 api  # API logs
docker compose stop                # stop, preserve data
docker compose up -d               # start again
```

Named Docker volumes retain database records (`dbdata`), encrypted files (`archive`), Ollama models (`ollama`), and speech models (`voicemodels`). Avoid `docker compose down -v` unless you intend to delete all of these.

The API health endpoint checks the database, not model readiness. The voice health endpoint also does not load models. A successful health check alone does not verify transcription or question answering. Scanned-PDF OCR and full cryptographic PDF signature validation are optional dependencies and are not installed in the default image.

## File structure

```text
firm-memory/
├── .env                    Private local settings and generated keys
├── .env.example            Shareable settings template, without secrets
├── docker-compose.yml      Starts and connects the five services and volumes
├── .dockerignore           Excludes secrets and local artifacts from API build
├── README.md               Product overview, permissions, limitations
├── SETUP.md                Setup commands and this code map
├── api/                    Python FastAPI backend; owns data and permissions
│   ├── Dockerfile
│   ├── requirements.txt
│   ├── app/
│   │   ├── main.py         App startup, migrations, routes, CORS, health
│   │   ├── seed.py         Fictional users, matters, documents and transcript
│   │   ├── core/
│   │   │   ├── config.py   All backend settings and defaults
│   │   │   ├── db.py       Database pool and SQL migration runner
│   │   │   ├── security.py Password hashing, login tokens, current user
│   │   │   ├── access.py   Role and matter-access rules
│   │   │   └── audit.py    Audit-event recording
│   │   ├── routes/         HTTP endpoints: auth, ask, documents, admin,
│   │   │                  speakers, integrity and audit
│   │   ├── ingest/         Parse files/transcripts, split text, index chunks
│   │   ├── services/
│   │   │   ├── search.py   Permission-filtered hybrid retrieval and citations
│   │   │   ├── embeddings.py  Ollama, optional local and test embeddings
│   │   │   ├── llm.py      Ollama/OpenAI-compatible/extractive answer writers
│   │   │   ├── archive.py  Encrypted file storage and de-duplication
│   │   │   ├── ledger.py   HMAC-sealed custody records
│   │   │   ├── inspect.py  Document metadata inspection
│   │   │   ├── voice_client.py  Calls the internal voice service
│   │   │   └── textutil.py Shared text helpers
│   │   └── migrations/    Versioned SQL schema, indexes and triggers
│   └── tests/             API, permissions, search, archive and integrity tests
├── voice/                  Separate Python service for speech processing
│   ├── Dockerfile
│   ├── requirements.txt
│   ├── app/
│   │   ├── main.py         Transcription, meeting processing, voice enrollment
│   │   ├── engines.py      Loads Whisper and SpeechBrain models
│   │   └── diarize.py      Speaker clustering and labels
│   └── tests/             Voice-processing tests using stand-ins
├── web/                    Next.js / React / TypeScript frontend
│   ├── Dockerfile
│   ├── package.json        Scripts and JavaScript dependencies
│   ├── package-lock.json   Resolved dependency versions
│   ├── next.config.mjs     Standalone Docker build configuration
│   ├── app/
│   │   ├── page.tsx        Ask screen
│   │   ├── login/          Sign-in screen
│   │   ├── library/        Documents and calls screen
│   │   ├── admin/          People and matters screen
│   │   ├── audit/          Audit screen
│   │   ├── layout.tsx      Shared root layout
│   │   └── globals.css     Global styles
│   ├── components/        Reusable shell, recorder, ReadAloud, citations, file checks
│   └── lib/               API client, shared types and UI helpers
└── samples/docs/           Fictional text documents and a call transcript
```

## How a request travels

**Upload:** `web/app/library` → `api/app/routes/documents.py` → encrypted archive and custody record → `ingest/pipeline.py` → parser/chunker → embeddings → PostgreSQL. Audio goes through the voice service before its transcript is indexed.

**Question:** `web/app/page.tsx` → `routes/ask.py` → `services/search.py` → search only permitted chunks → `services/llm.py` → answer and citations → frontend.

For UI changes, start in `web/app` or `web/components`. For access rules, start in `api/app/core/access.py`. For retrieval and answer behavior, start in `api/app/services/search.py` and `llm.py`. For database changes, add a SQL migration under `api/app/migrations`.

## Voice use

On **Ask**, record a question with the microphone and stop recording to submit it. The transcript is shown as the question. After the cited answer appears, select **Read aloud**; use **Stop reading** to stop. Playback needs an installed English system voice supported by the browser. Microphone capture needs microphone permission and localhost or HTTPS.

The RAG copy is connected through `VOICE_SERVICE_URL=http://localhost:8100`; the voice service handles its microphone audio instead of Groq STT. All runtime code needed by Firm Memory lives in this repository. It does not import modules from either RAG folder.
