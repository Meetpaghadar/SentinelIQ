from __future__ import annotations

from functools import lru_cache
from pathlib import Path
from typing import Any

import tomli as tomllib
from pydantic import Field
from pydantic.fields import FieldInfo
from pydantic_settings import (
    BaseSettings,
    PydanticBaseSettingsSource,
    SettingsConfigDict,
)


def _load_toml_defaults() -> dict[str, Any]:
    path = Path("config/settings.toml")

    if not path.is_file():
        return {}

    with path.open("rb") as handle:
        payload = tomllib.load(handle)

    app = payload.get("app", {})
    defaults: dict[str, Any] = {}

    for key in ("env", "log_level", "host", "port"):
        if key in app:
            defaults[key] = app[key]

    return defaults


class TomlFileSource(PydanticBaseSettingsSource):
    def __init__(self, settings_cls: type[BaseSettings]) -> None:
        super().__init__(settings_cls)
        self._data = _load_toml_defaults()

    def get_field_value(
        self,
        field: FieldInfo,
        field_name: str,
    ) -> tuple[Any, str, bool]:
        value = self._data.get(field_name)
        return value, field_name, False

    def prepare_field_value(
        self,
        field_name: str,
        field: FieldInfo,
        value: Any,
        value_is_complex: bool,
    ) -> Any:
        return value

    def __call__(self) -> dict[str, Any]:
        values: dict[str, Any] = {}

        for field_name, field in self.settings_cls.model_fields.items():
            value, key, is_complex = self.get_field_value(field, field_name)

            if value is not None:
                values[key] = self.prepare_field_value(
                    field_name,
                    field,
                    value,
                    is_complex,
                )

        return values


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
        populate_by_name=True,
    )

    env: str = Field(
        default="development",
        validation_alias="SENTINELIQ_ENV",
    )

    log_level: str = Field(
        default="INFO",
        validation_alias="SENTINELIQ_LOG_LEVEL",
    )

    host: str = Field(
        default="0.0.0.0",
        validation_alias="SENTINELIQ_HOST",
    )

    port: int = Field(
        default=8000,
        validation_alias="SENTINELIQ_PORT",
    )

    database_url: str | None = Field(
        default=None,
        validation_alias="SENTINELIQ_DATABASE_URL",
    )

    openai_api_key: str | None = Field(
        default=None,
        validation_alias="SENTINELIQ_OPENAI_API_KEY",
    )
    jev_enabled: bool = Field(
        default=False,
        validation_alias="SENTINELIQ_JEV_ENABLED",
    )

    jev_api_key: str | None = Field(
        default=None,
        validation_alias="SENTINELIQ_JEV_API_KEY",
        repr=False,
    )

    jev_model: str = Field(
        default="jev-latest",
        validation_alias="SENTINELIQ_JEV_MODEL",
    )

    jev_timeout_seconds: float = Field(
        default=10.0,
        gt=0,
        validation_alias="SENTINELIQ_JEV_TIMEOUT_SECONDS",
    )

    jev_min_route_confidence: float = Field(
        default=0.6,
        ge=0.0,
        le=1.0,
        validation_alias="SENTINELIQ_JEV_MIN_ROUTE_CONFIDENCE",
    )
    allow_internal_external_processing: bool = Field(
        default=False,
        validation_alias=("SENTINELIQ_ALLOW_INTERNAL_EXTERNAL_PROCESSING"),
    )

    cache_enabled: bool = Field(
        default=False,
        validation_alias="SENTINELIQ_CACHE_ENABLED",
    )

    embedding_model: str = Field(
        default="text-embedding-3-small",
        validation_alias="SENTINELIQ_EMBEDDING_MODEL",
    )
    generation_model: str = Field(
        default="gpt-5.4-nano",
        validation_alias="SENTINELIQ_GENERATION_MODEL",
    )
    retrieval_min_similarity: float = Field(
        default=0.20,
        validation_alias="SENTINELIQ_RETRIEVAL_MIN_SIMILARITY",
    )
    jwt_secret_key: str | None = Field(
        default=None,
        validation_alias="SENTINELIQ_JWT_SECRET_KEY",
    )

    jwt_algorithm: str = Field(
        default="HS256",
        validation_alias="SENTINELIQ_JWT_ALGORITHM",
    )

    @classmethod
    def settings_customise_sources(
        cls,
        settings_cls: type[BaseSettings],
        init_settings: PydanticBaseSettingsSource,
        env_settings: PydanticBaseSettingsSource,
        dotenv_settings: PydanticBaseSettingsSource,
        file_secret_settings: PydanticBaseSettingsSource,
    ) -> tuple[PydanticBaseSettingsSource, ...]:
        return (
            init_settings,
            env_settings,
            dotenv_settings,
            TomlFileSource(settings_cls),
            file_secret_settings,
        )

    def safe_display(self) -> dict[str, str | int]:
        return {
            "environment": self.env,
            "log_level": self.log_level,
            "host": self.host,
            "port": self.port,
        }


@lru_cache
def get_settings() -> Settings:
    return Settings()
