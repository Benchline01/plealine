# plealine


A private assistant for a professional firm's documents and calls. Staff ask a question and get an answer
with the exact source: the document and page, or the call, speaker and timestamp. Each person only gets
answers from what their role allows, and every question is on record.

Built by Ritesh Pandey and Atharva Sharma as a new, jointly owned venture. Phase 1 (demo build) of the plan.

## What works today

| Part | Status |
|---|---|
| Login, roles (partner, associate, clerk, HR, admin), clients, matters, who is on which matter | Done |
| Permission filter **inside** the search query, so the model never sees what the user may not read | Done, tested |
| Encrypted archive with per-firm de-duplication, versions, retention dates, full deletion | Done, tested |
| PDF, Word, text ingestion; scanned pages use OCR if Tesseract is installed | Done (OCR optional) |
| Hybrid search (meaning + keywords), rank fusion, optional reranker, "not found" gate | Done, tested |
| Answers that cite [n] sources, from Groq (or an optional local Ollama model) | Done |
| Calls and meetings: upload recording, transcript split by speaker, names for enrolled voices | Done (see note) |
| Voice notes after calls, and asking by voice | Done |
| Enrolled voices with consent reference; delete on request | Done |
| Append-only audit log with CSV export | Done, tested |
| Custody record: who added each file, when, from which device and IP, its SHA-256 fingerprint | Done, tested |
| Tamper checks: per-file re-check, "Verify a copy", whole-archive check against a sealed (HMAC-chained) ledger | Done, tested |
| Metadata checks on PDF and Word files: dates, editing software, re-saves, signatures, tracked changes | Done, tested |
| Web app: Ask, Documents & calls, People & matters, Audit log | Done |

**Note on models.** The Whisper, ECAPA and language-model code paths are written against their documented
APIs but could not be run in the build environment (no model downloads there). Everything around them is
tested with stand-ins. Run the steps in "First real run" below before any demo.

## Architecture

```
 Web app (Next.js) ──► API (FastAPI) ──► PostgreSQL + pgvector  (one database per firm)
                         │   │
                         │   └──► Encrypted archive on disk (files and call audio)
                         ├──► Ollama: answering model (Qwen/Llama/Mistral) and embeddings (bge-m3)
                         └──► Voice service (FastAPI): faster-whisper + SpeechBrain ECAPA
```

- **One deployment per firm.** Its own database and archive, so one firm's data can never reach another's.
- **The API owns all data.** The voice service is stateless; voiceprints, audio and transcripts live in the
  API's database and archive, so deleting something deletes it everywhere.
- **Identity comes from login**, never from the voice. Speaker recognition only labels speakers.

### Who sees what (`api/app/core/access.py`)

| Role | Client matters | Firm-wide docs | HR docs | Manage users | Audit log |
|---|---|---|---|---|---|
| partner | all | yes | yes | no | yes |
| associate, clerk | only assigned | yes | no | no | no |
| hr | only assigned | yes | yes | no | no |
| admin | none | yes | no | yes | yes |

### Custody and tamper checks (`api/app/services/ledger.py`, `inspect.py`, `routes/integrity.py`)

**On upload** the API records, on the document itself and in a separate ledger, who added the file (from
their login, not from anything in the file), when (database clock), from where (IP, browser and device) and
the file's SHA-256 fingerprint. The ledger can only be added to (a database trigger blocks edits and
deletes), and each entry is sealed with an HMAC that includes the previous entry's seal, so editing or
removing an entry breaks every seal after it. Set `FM_LEDGER_KEY` to keep the sealing key separate from
the login secret.

**After upload** three checks find changes:

| Check | Who | What it catches |
|---|---|---|
| File record ("Record" in the Library) | anyone who can see the file | the archived file was edited or replaced on disk; the database was pointed at a different file; the file's ledger entries were edited |
| Verify a copy | anyone | a file someone sent you differs by even one byte from the library copy (only files you may see are compared, so it never reveals other clients' files) |
| Check the archive | partners, admin | the same checks for every file, plus the whole ledger chain; shows the latest seal to note down outside the system |

**Before upload** the file's own metadata is read once on arrival and kept with it: creation and
modification dates (modified before created, dates in the future, edited long after creation), editing
software such as Photoshop, how many times a PDF was saved, whether a digital signature covers the whole
file or content was added after signing (full cryptographic check if `pyhanko` is installed), and in Word
files the author, last editor, tracked changes and comments. These are **warning signs, not proof**: metadata
can be stripped or forged, and the app says so. Text files and transcripts carry no such metadata.

### The transcript format (voice service ↔ search)

```json
{
  "language": "en", "duration": 412.0, "speaker_count": 2,
  "segments": [
    {"speaker": "Priya Shah", "speaker_id": "…", "known": true, "start": 3.2, "end": 11.8, "lang": "en", "text": "…"}
  ]
}
```

Search splits transcripts by speaker turns in windows of about 90 seconds, keeping names and times.

## Quick start with Docker

See [SETUP.md](SETUP.md) for environment variables, key handling, daily Docker commands, and a file-by-file project map.

```bash
cp .env.example .env               # set local secrets and FM_OPENAI_API_KEY
docker compose up -d --build
docker compose exec api python -m app.seed --accounts-only  # login works before model downloads
docker compose exec ollama ollama pull bge-m3
# Groq answers require FM_OPENAI_API_KEY in .env; no local answering-model download is needed.
docker compose exec api python -m app.seed   # fictional demo data
```

Open http://localhost:3000 and sign in as any demo user with password `demo-password-123`:
`anita@demo.law` (partner), `priya@demo.law` (associate, Mehta matter), `rohan@demo.law` (associate, Kapoor
matter), `meena@demo.law` (clerk), `kavita@demo.law` (HR), `admin@demo.law` (admin).

The configured Groq model answers in the cloud; questions and permission-filtered source passages are sent to Groq. Embeddings and audio transcription run locally. If you select Ollama for answers instead, download its answering model; CPU generation can be slow.
Back up `FM_ARCHIVE_KEY`: without it the archive cannot be read.

## Voice and Groq integration

Firm Memory uses the same `openai/gpt-oss-120b` Groq answering model as the RAG copy, through its existing OpenAI-compatible client. Its own search, access checks, archive, and citations remain authoritative. It runs independently of both RAG folders.

- **Voice input:** click the microphone on Ask, speak, then stop. Local Whisper returns the question; the same permission-filtered search and Groq answer path handles typed and spoken questions.
- **Spoken answers:** click **Read aloud** below an answer. **Stop reading** stops playback. This uses an installed English system/browser voice; no extra TTS API key or service is required. If none is available, the control explains how to enable one. Leaving the answer stops speech.
- **RAG copy:** `/Users/atharva/RAG-pipeline copy` now sends transcription requests to `http://localhost:8100/v1/transcribe`, the localhost-only published voice service. Its existing authenticated API contract is unchanged. The main RAG project is not used or modified by this integration.

The voice container accepts multipart `audio` and optional `language`, returning `text`, `language`, `model`, `duration`, and timestamped `segments`. It is an internal computation service with no user database; keep port 8100 restricted to localhost. Browser clients continue to use their application's authenticated API.

## Local development

```bash
python -m venv .venv && . .venv/bin/activate
pip install -r api/requirements.txt -r voice/requirements.txt pytest
# Postgres 16 with pgvector, database firm_memory, user fm/fm
cd api && python -m app.seed && uvicorn app.main:app --reload --port 8000
cd voice && uvicorn app.main:app --port 8100
cd web && npm install && npm run dev
```

**Offline mode** (no models at all, for tests or a quick look): set `FM_EMBED_PROVIDER=hash`,
`FM_EMBED_DIM=512`, `FM_LLM_PROVIDER=extractive`. It matches words rather than meaning, and answers by
quoting the best sentences. Permissions, citations, audit and deletion behave exactly the same.

## Tests

```bash
cd api && python -m pytest      # 45 tests, against a real Postgres + pgvector test database
cd voice && python -m pytest    # 8 tests: speaker counting, splitting, naming, enrolment
cd web && npx next build        # type-checks and builds the app
```

The API tests check, among other things: a junior never receives another client's documents; partners see
all matters; HR documents stay with HR and partners; questions outside the documents are refused; deletion
removes index entries and unused archive files; the audit log cannot be edited; a file changed on disk, a
swapped database record and an edited ledger entry are each detected; Verify a copy never matches files the
user can't see; metadata checks flag Photoshop-made and backdated PDFs, re-saved PDFs and Word tracked changes.

## First real run (before the first demo)

1. Pull the models above and set `FM_EMBED_DIM` to match the embedding model **before** the first
   migration (bge-m3 = 1024).
2. Run 20 legal-style questions over the sample documents with two answering models; keep the better one.
3. Upload a real 10-minute recording with 4–6 people; check speaker counts and names. Tune
   `VOICE_CLUSTER_THRESHOLD` (default 0.55) and `VOICE_MATCH_THRESHOLD` (default 0.5).
4. Tune `FM_MIN_SIMILARITY` (or add a reranker with `FM_RERANKER_MODEL`) so off-topic questions are refused
   and real ones are not.

## Not built yet (from the plan)

- WhatsApp Business API, Google Drive / OneDrive connectors with permission copying, Zoom/Teams/Meet import
- Single sign-on with Google or Microsoft; MCP server for Copilot/Claude; Word and Google Docs add-ons
- Background job queue (ingestion runs in-process today), rate limits, monitoring, self-hosted installer
- Indian-language speech; per-segment language detection (today the language is detected per recording)

## Where the ideas came from

Know-how only, no copied code: Atharva's RAG pipeline (hybrid search, reranking, citations, confidence gate),
Ritesh's speech project (the SpeechBrain ECAPA choice for speaker identification) and LearnCraft (role-based
login, the archive design).

## Architecture refactor status

A capability registry, a three-layer policy engine (feature / data / action), a shared evidence schema and
a bounded, failure-isolated pipeline orchestrator now exist in `api/app/engine/` (Phase 1). `/v1/ask` is
unchanged; `POST /v1/query` returns orchestrated evidence and `GET /v1/capabilities` lists what the signed-in
user may use. Phase 2 (retrieval strategies: adaptive K, MMR, near-duplicate suppression, parallel queries, a benchmark in
`eval/bench.py`) is partly implemented and **off by default**. Phases 3 to 5 are **not** implemented. See [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) for the
audit, what was verified, known limits and next steps.
