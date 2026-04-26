from functools import lru_cache
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    OLLAMA_BASE_URL: str = "http://localhost:11434"
    OLLAMA_MODEL: str = "llama3.1:8b"
    # Optional override used only for the final evaluation call. Empty
    # means "use OLLAMA_MODEL". Pick something small/fast like "mistral:latest".
    OLLAMA_EVAL_MODEL: str = ""
    OLLAMA_TIMEOUT: int = 120
    # Longer timeout for the final evaluation (long transcript -> slow JSON).
    OLLAMA_EVAL_TIMEOUT: int = 600

    # --- Evaluator provider ---
    # "ollama" (default) or "github" (uses GitHub Models OpenAI-compatible API).
    EVAL_PROVIDER: str = "ollama"
    # Required if EVAL_PROVIDER=github. Use a fine-grained PAT with
    # "models: read" permission, or a classic PAT for github.com.
    # NEVER hardcode here - set via .env (which is gitignored).
    GITHUB_TOKEN: str = ""
    GITHUB_MODELS_BASE_URL: str = "https://models.github.ai/inference"
    GITHUB_MODELS_MODEL: str = "openai/gpt-4o-mini"
    GITHUB_MODELS_TIMEOUT: int = 120
    # Path to a custom CA bundle (e.g. corporate root cert). Empty = use certifi.
    GITHUB_CA_BUNDLE: str = ""
    # Set to "false" to disable TLS verification (INSECURE - local dev only,
    # use to bypass corporate TLS interception when you can't get the root CA).
    GITHUB_SSL_VERIFY: bool = True

    DATABASE_URL: str = "sqlite:///./sdinterviewer.db"

    API_HOST: str = "0.0.0.0"
    API_PORT: int = 8000


@lru_cache
def get_settings() -> Settings:
    return Settings()
