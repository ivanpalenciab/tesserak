from functools import lru_cache
from urllib.parse import quote_plus

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """Configuración centralizada de Tesserak External API."""

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
        case_sensitive=False,
    )

    # Aplicación
    app_name: str = Field(default="Tesserak External API", alias="APP_NAME")
    app_version: str = Field(default="1.0.0", alias="APP_VERSION")
    app_env: str = Field(default="development", alias="APP_ENV")
    debug: bool = Field(default=False, alias="DEBUG")
    host: str = Field(default="0.0.0.0", alias="HOST")
    port: int = Field(default=8000, alias="PORT")

    # Base de datos
    database_url: str | None = Field(default=None, alias="DATABASE_URL")
    database_host: str = Field(default="localhost", alias="DATABASE_HOST")
    database_port: int = Field(default=5432, alias="DATABASE_PORT")
    database_name: str = Field(default="tesserak", alias="DATABASE_NAME")
    database_user: str = Field(default="tesserak", alias="DATABASE_USER")
    database_password: str = Field(default="tesserak", alias="DATABASE_PASSWORD")

    # Seguridad JWT
    jwt_secret: str = Field(
        default="tesserak-external-api-dev-secret-cambiar-en-produccion",
        alias="EXTERNAL_API_JWT_SECRET",
    )
    jwt_algorithm: str = Field(default="HS256", alias="JWT_ALGORITHM")
    jwt_expire_minutes: int = Field(default=60, ge=1, le=1440, alias="JWT_EXPIRE_MINUTES")
    jwt_issuer: str = Field(default="tesserak-external-api", alias="JWT_ISSUER")

    # CORS
    cors_origins: str = Field(default="*", alias="CORS_ORIGINS")

    # Rate limiting y protección HTTP
    rate_limit_enabled: bool = Field(default=True, alias="RATE_LIMIT_ENABLED")
    rate_limit_auth_per_minute: int = Field(default=15, ge=1, le=1000, alias="RATE_LIMIT_AUTH_PER_MINUTE")
    rate_limit_api_per_minute: int = Field(default=120, ge=1, le=10000, alias="RATE_LIMIT_API_PER_MINUTE")
    rate_limit_window_seconds: int = Field(default=60, ge=1, le=3600, alias="RATE_LIMIT_WINDOW_SECONDS")
    max_request_body_bytes: int = Field(default=1_048_576, ge=1024, le=10_485_760, alias="MAX_REQUEST_BODY_BYTES")

    # Secretos opcionales para verificar firmas HMAC de webhooks E-Commerce
    shopify_webhook_secret: str | None = Field(default=None, alias="SHOPIFY_WEBHOOK_SECRET")
    woocommerce_webhook_secret: str | None = Field(default=None, alias="WOOCOMMERCE_WEBHOOK_SECRET")

    @property
    def sqlalchemy_database_uri(self) -> str:
        """Construye la URI SQLAlchemy para PostgreSQL usando psycopg v3."""
        if self.database_url:
            uri = self.database_url.strip()
            if uri.startswith("postgres://"):
                return uri.replace("postgres://", "postgresql+psycopg://", 1)
            if uri.startswith("postgresql://"):
                return uri.replace("postgresql://", "postgresql+psycopg://", 1)
            return uri

        user = quote_plus(self.database_user)
        password = quote_plus(self.database_password)
        return (
            f"postgresql+psycopg://{user}:{password}"
            f"@{self.database_host}:{self.database_port}/{self.database_name}"
        )

    @property
    def cors_origins_list(self) -> list[str]:
        raw = self.cors_origins.strip()
        if not raw or raw == "*":
            return ["*"]
        return [origin.strip() for origin in raw.split(",") if origin.strip()]


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    return Settings()
