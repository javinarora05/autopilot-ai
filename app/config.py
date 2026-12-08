from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")

    app_env: str = "development"
    database_url: str = "sqlite:///./autopilot.db"

    llm_provider: str = "auto"  # "gemini", "openai", "openrouter", "mock", or "auto"
    gemini_api_key: str = ""
    openai_api_key: str = ""
    openrouter_api_key: str = ""
    openrouter_base_url: str = "https://openrouter.ai/api/v1"

    small_model: str = "gemini-2.0-flash-lite"
    strong_model: str = "gemini-2.5-flash"

    small_model_input_cost: float = 0.075
    small_model_output_cost: float = 0.30
    strong_model_input_cost: float = 0.15
    strong_model_output_cost: float = 0.60

    max_discount_percent: float = 5.0
    llm_timeout_seconds: int = 15
    llm_max_retries: int = 2

    # Security & Webhook settings
    admin_api_token: str = "dev-local-token"
    whatsapp_verify_token: str = "dev-verify-token"
    whatsapp_app_secret: str = ""

    @property
    def resolved_provider(self) -> str:
        if self.llm_provider != "auto":
            return self.llm_provider
        if self.openrouter_api_key:
            return "openrouter"
        if self.gemini_api_key:
            return "gemini"
        if self.openai_api_key:
            return "openai"
        return "mock"


settings = Settings()
