"""Application settings loaded from backend/.env via Pydantic Settings."""

from pathlib import Path
from pydantic import SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict

BACKEND_DIR = Path(__file__).resolve().parents[2]


class Settings(BaseSettings):
    """Runtime configuration for the AyurPramana backend."""

    APP_NAME: str = "AyurPramana"
    APP_VERSION: str = "0.1.0"
    ENVIRONMENT: str = "development"
    CORS_ORIGINS: str = "http://localhost:5173,http://127.0.0.1:5173"
    DATABASE_PATH: str = str(BACKEND_DIR / "data" / "ayurpramana.db")
    MODEL_PROVIDER: str = "mock"
    MODEL_ID: str = "mock-ayurpramana-dev"
    MODEL_ENDPOINT_URL: str | None = None
    MODEL_API_KEY: SecretStr | None = None
    MODEL_MAX_CONTEXT_TOKENS: int = 2048
    MODEL_OUTPUT_TOKENS: int = 512
    MODEL_TIMEOUT_SECONDS: float = 20.0
    EMBEDDING_PROVIDER: str = "disabled"
    EMBEDDING_MODEL_ID: str = "mock-embedding-dev"
    EMBEDDING_DIMENSION: int = 16
    EMBEDDING_ENDPOINT_URL: str | None = None
    EMBEDDING_API_KEY: SecretStr | None = None
    EMBEDDING_TIMEOUT_SECONDS: float = 20.0
    RETRIEVAL_STRICT_HYBRID: bool = False
    RETRIEVAL_RRF_K: int = 60
    RETRIEVAL_LEXICAL_WEIGHT: float = 1.0
    RETRIEVAL_SEMANTIC_WEIGHT: float = 1.0
    RETRIEVAL_POOL_MULTIPLIER: int = 3
    RETRIEVAL_MIN_POOL_SIZE: int = 30
    RETRIEVAL_MAX_POOL_SIZE: int = 150

    model_config = SettingsConfigDict(
        env_file=BACKEND_DIR / ".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    @property
    def cors_origins_list(self) -> list[str]:
        """Parse comma-separated CORS origins into a clean list."""
        return [origin.strip() for origin in self.CORS_ORIGINS.split(",") if origin.strip()]


settings = Settings()
