"""Application settings, read from the environment (and .env when running locally)."""

from datetime import date
from decimal import Decimal
from functools import lru_cache
from pathlib import Path

from pydantic import Field, SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    # repr=False: connection strings can contain passwords.
    database_url: str = Field("postgresql+psycopg://localhost:5432/docintel", repr=False)
    redis_url: str = Field("redis://localhost:6379/0", repr=False)
    api_key: SecretStr = SecretStr("")
    groq_api_key: SecretStr = SecretStr("")
    groq_base_url: str = "https://api.groq.com/openai/v1"
    groq_model: str = "openai/gpt-oss-120b"
    llm_fallback_model: str = "openai/gpt-oss-20b"  # used when the primary is rate limited
    llm_reasoning_effort: str = "low"  # sent only to the gpt-oss models
    llm_timeout_seconds: float = 60.0
    llm_max_retries: int = 2
    llm_switch_after_seconds: float = 5.0  # longer rate-limit waits go to the fallback
    llm_max_wait_seconds: float = 90.0  # longest wait before the document fails
    # Document text per request, sized so prompt plus answer stays under 8,000 tokens.
    llm_max_input_chars: int = 3500
    llm_max_output_tokens: int = 5000
    llm_concurrency: int = 3  # invoices of one file extracted at the same time
    llm_cache_ttl_seconds: int = 7 * 24 * 3600

    full_pass_max_pages: int = 6
    header_pages: int = 3
    totals_pages: int = 2
    extraction_batch_size: int = 10  # invoices per task before it re-queues itself

    upload_dir: Path = Path("uploads")
    max_upload_mb: int = 50
    max_files_per_request: int = 20
    allowed_origins: str = "http://localhost:3000"

    ocr_langs: str = "eng"
    ocr_min_confidence: float = 60.0
    ocr_timeout_seconds: int = 120
    ocr_dpi: int = 300
    pdf_min_text_chars: int = 30
    ocr_parallel_pages: int = 4  # pages of one file read at the same time

    max_pdf_pages: int = 2000
    max_image_pixels: int = 80_000_000
    max_sheet_rows: int = 100_000
    sheet_rows_per_page: int = 200
    max_uncompressed_mb: int = 500
    page_commit_batch: int = 25

    amount_tolerance: Decimal = Decimal("0.01")
    line_sum_tolerance_ratio: Decimal = Decimal("0.005")
    max_tax_rate: Decimal = Decimal("0.30")
    min_invoice_date: date = date(2000, 1, 1)
    max_future_days: int = 30
    min_llm_confidence: float = 0.6

    embedding_model: str = "sentence-transformers/all-MiniLM-L6-v2"
    embedding_batch_size: int = 64
    chunk_chars: int = 800  # MiniLM reads at most 256 tokens per chunk
    chunk_overlap: int = 100
    warm_models: bool = True  # load the embedding model at start, not on first use
    search_candidates: int = 50

    rate_limit_default: str = "600/minute"
    rate_limit_upload: str = "30/minute"

    task_soft_time_limit: int = 3600
    task_time_limit: int = 3900
    task_max_retries: int = 3

    @property
    def max_upload_bytes(self) -> int:
        return self.max_upload_mb * 1024 * 1024

    @property
    def allowed_origin_list(self) -> list[str]:
        return [origin.strip() for origin in self.allowed_origins.split(",") if origin.strip()]


@lru_cache
def get_settings() -> Settings:
    return Settings()
