from functools import lru_cache

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    database_url: str = "sqlite:///./surplusdsz.db"
    jwt_secret: str = "dev-change-me"
    jwt_expire_days: int = 7
    cors_origins: str = "http://localhost:3000"
    timezone: str = "Asia/Shanghai"
    bootstrap_admin_email: str = "admin@surplus.local"
    bootstrap_admin_password: str = "surplusdsz"
    bootstrap_invite_codes: str = "WELCOME,WELCOME2"
    # seed the three demo machines on an empty database
    bootstrap_demo: bool = True
    # login / register must send the password encrypted (app.login_crypto)
    require_encrypted_password: bool = True
    max_images_per_user: int = 10
    public_app_url: str = "http://localhost:3000"
    # nginx sends this in X-Surplus-Edge; only then is its X-Forwarded-For trusted (empty: trust
    # X-Forwarded-For from a local peer, for development without nginx)
    edge_secret: str = ""
    smtp_host: str = ""
    smtp_port: int = 587
    smtp_user: str = ""
    smtp_password: str = ""
    smtp_from: str = ""
    smtp_starttls: bool = True

    model_config = SettingsConfigDict(
        env_file=(".env", "../.env"),
        extra="ignore",
    )

    @property
    def cors_origin_list(self) -> list[str]:
        return [item.strip() for item in self.cors_origins.split(",") if item.strip()]

    @property
    def is_sqlite(self) -> bool:
        return self.database_url.startswith("sqlite")

    @property
    def bootstrap_invite_code_list(self) -> list[str]:
        return [item.strip() for item in self.bootstrap_invite_codes.split(",") if item.strip()]


@lru_cache
def get_settings() -> Settings:
    return Settings()
