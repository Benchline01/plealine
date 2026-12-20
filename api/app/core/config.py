"""Settings for one firm's deployment. Every value can be set by environment variable (prefix FM_)."""
from functools import lru_cache
from pathlib import Path

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="FM_", env_file=".env", extra="ignore")

    # Firm identity (one deployment = one firm, its own database and storage)
    firm_name: str = "Demo Law Chambers"

    # Database
    database_url: str = "postgresql://fm:fm@localhost:5432/firm_memory"
    redis_url: str | None = None

    # Auth
    secret_key: str = "change-me-in-production"
    token_hours: int = 12
    ledger_key: str | None = None  # signs the custody ledger; defaults to a key derived from secret_key

    # Archive (encrypted file store)
    data_dir: Path = Path("data")
    archive_key: str | None = None  # Fernet key; generated into data_dir on first run if missing
    max_upload_mb: int = 200

    # Embeddings: "ollama" (bge-m3 etc. served by Ollama), "sentence-transformers", or "hash" (offline/tests)
    embed_provider: str = "ollama"
    embed_model: str = "bge-m3"
    embed_dim: int = 1024

    # Answering model: "ollama", "openai" (any OpenAI-compatible server), or "extractive" (no model; quotes sources)
    llm_provider: str = "ollama"
    llm_model: str = "qwen2.5:7b-instruct"
    ollama_url: str = "http://localhost:11434"
    openai_base_url: str = "http://localhost:8001/v1"
    openai_api_key: str = ""

    # Optional cross-encoder reranker (ONNX or sentence-transformers)
    onnx_reranker_dir: str | None = None
    rerank_tokenizer: str = "cross-encoder/ms-marco-MiniLM-L-6-v2"
    reranker_model: str | None = None
    reranker_min_score: float = 0.0

    # Search
    candidates: int = 30
    top_k: int = 5
    min_similarity: float = 0.35  # confidence gate when no reranker is configured
    guardrails_enabled: bool = True
    rephraser_enabled: bool = True
    memory_max_turns: int = 5
    current_versions_only: bool = True  # hide a document version once a newer ready version exists

    # Retrieval strategies. Defaults reproduce the original behaviour; enable only what a benchmark supports.
    retrieval_parallel: bool = False   # run the vector and keyword queries concurrently (separate connections)
    retrieval_workers: int = 4
    hnsw_ef_search: int | None = None  # raise (e.g. 200-400) if permission-filtered vector search returns too few rows at scale
    select_mode: str = "fixed"         # "fixed" (top_k) or "adaptive" (score-relative cutoff)
    adaptive_min_k: int = 2
    adaptive_max_k: int = 8
    adaptive_floor: float = 0.5        # keep candidates scoring >= this share of the best; calibrate on eval data
    mmr_lambda: float | None = None    # None = off
    dedupe_near_duplicates: bool = False
    dedupe_similarity: float = 0.97
    dedupe_overlap: float = 0.9

    # Orchestrator (api/app/engine)
    tenant_id: str = "default"  # one deployment = one tenant today; carried through every execution context
    disabled_capabilities: list[str] = []  # capability ids switched off for this deployment
    engine_max_concurrency: int = 4  # pipelines running at once, capped below the DB pool size
    engine_pipeline_timeout_s: float = 20.0
    engine_retries: int = 1  # extra attempts for transient pipeline failures

    # Voice service
    voice_url: str = "http://localhost:8100"

    # Web app origin(s) allowed to call the API
    cors_origins: list[str] = ["http://localhost:3000"]


@lru_cache
def get_settings() -> Settings:
    return Settings()
