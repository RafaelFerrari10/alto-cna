"""Carregamento e validação do arquivo YAML de configuração."""

from __future__ import annotations

import os
import re
from pathlib import Path
from typing import Any

import yaml
from dotenv import load_dotenv
from pydantic import BaseModel, Field, model_validator

VAR_RE = re.compile(r"\$\{([^}]+)\}")


class AppConfig(BaseModel):
    base_url: str = ""
    headless: bool = False
    viewport: dict[str, int] = Field(
        default_factory=lambda: {"width": 390, "height": 844}
    )
    device_scale_factor: int = 2
    is_mobile: bool = True
    has_touch: bool = True
    locale: str = "pt-BR"
    timezone_id: str = "America/Sao_Paulo"
    slow_mo: int = 150
    default_timeout: int = 15_000
    storage_state: str = ".state/state.json"
    artifacts_dir: str = "artifacts"
    # Caminho opcional para um Chromium já instalado (ou env CNA_CHROMIUM_PATH)
    executable_path: str = ""


class CredentialsConfig(BaseModel):
    username_env: str = "CNA_USERNAME"
    password_env: str = "CNA_PASSWORD"


class Step(BaseModel):
    """Uma etapa declarativa. Campos não usados por uma action são ignorados."""

    action: str
    note: str | None = None
    enabled: bool = True

    # navegação / alvo
    url: str | None = None
    selector: str | None = None
    text: str | None = None
    pattern: str | None = None
    condition_selector: str | None = None
    index: int = 0

    # valores
    value: str | None = None
    value_env: str | None = None
    timeout: int | None = None
    exact: bool = False
    attribute: str | None = None

    # saída
    name: str | None = None
    save_as: str | None = None

    # composição
    steps: list["Step"] = Field(default_factory=list)
    task: str | None = None
    times: int = 1
    hook: str | None = None

    @model_validator(mode="after")
    def check_required_fields(self) -> "Step":
        needs_selector = {
            "fill",
            "click",
            "click_first",
            "press",
            "select_option",
            "wait_for",
            "extract_text",
            "extract_all",
            "assert_visible",
            "scroll",
            "if_visible",
        }
        if self.action in needs_selector and not self.selector:
            raise ValueError(f"action '{self.action}' exige 'selector'")
        if self.action == "goto" and not self.url:
            raise ValueError("action 'goto' exige 'url'")
        if self.action in {"click_text", "extract_text"} and not (
            self.selector or self.text
        ):
            raise ValueError(f"action '{self.action}' exige 'selector' ou 'text'")
        if self.action == "run_task" and not self.task:
            raise ValueError("action 'run_task' exige 'task'")
        if self.action == "hook" and not self.hook:
            raise ValueError("action 'hook' exige 'hook'")
        return self


Step.model_rebuild()


class Task(BaseModel):
    description: str = ""
    steps: list[Step] = Field(default_factory=list)


class AutomationConfig(BaseModel):
    app: AppConfig = Field(default_factory=AppConfig)
    credentials: CredentialsConfig = Field(default_factory=CredentialsConfig)
    tasks: dict[str, Task] = Field(default_factory=dict)

    @classmethod
    def load(cls, path: str | Path) -> "AutomationConfig":
        load_dotenv()
        p = Path(path)
        if not p.exists():
            raise FileNotFoundError(f"Arquivo de configuração não encontrado: {p}")
        data: dict[str, Any] = yaml.safe_load(p.read_text(encoding="utf-8")) or {}
        config = cls.model_validate(data)
        if not config.app.base_url:
            config.app.base_url = os.getenv("CNA_BASE_URL", "")
        if not config.app.executable_path:
            config.app.executable_path = os.getenv("CNA_CHROMIUM_PATH", "")
        return config


def interpolate(value: str | None, config: AutomationConfig) -> str | None:
    """Resolve ${base_url} e ${NOME_DA_VARIAVEL} / ${env:NOME} a partir do ambiente."""
    if value is None:
        return None
    env = os.environ

    def replace(match: re.Match[str]) -> str:
        key = match.group(1)
        if key == "base_url":
            return config.app.base_url
        if key.startswith("env:"):
            key = key[4:]
        if key in env:
            return str(env[key])
        raise ValueError(
            f"Variável '{key}' não definida no ambiente. "
            f"Copie .env.example para .env e preencha."
        )

    return VAR_RE.sub(replace, value)
