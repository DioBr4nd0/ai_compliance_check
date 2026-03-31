from pydantic_settings import BaseSettings


class Settings(BaseSettings):
    ollama_base_url: str = "http://localhost:11434"
    ollama_model: str = "llama3.2:3b"
    ollama_timeout: int = 300

    scraper_headless: bool = True
    scraper_timeout_ms: int = 30_000

    chunk_size: int = 3500
    chunk_overlap: int = 200

    result_ttl_seconds: int = 3600
    log_level: str = "INFO"

    model_config = {"env_file": ".env", "env_file_encoding": "utf-8"}


settings = Settings()