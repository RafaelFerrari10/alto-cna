"""Tutor didático para atividades exportadas pelo CNA.

O tutor explica conceitos e oferece pistas; não envia respostas ao CNA.
"""
from __future__ import annotations

import json
import os
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any

DEFAULT_MODEL = "gemini-2.5-flash"
API_URL = "https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent"


def load_activity(path: str | Path) -> dict[str, Any]:
    """Carrega uma atividade exportada em JSON."""
    file_path = Path(path)
    try:
        data = json.loads(file_path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        raise ValueError(f"JSON de atividade inválido: {exc}") from exc
    if not isinstance(data, dict):
        raise ValueError("O arquivo deve conter um objeto JSON.")
    return data


def build_prompt(activity: dict[str, Any], question: str = "") -> str:
    """Cria um prompt que prioriza explicações e raciocínio do estudante."""
    context = json.dumps(activity, ensure_ascii=False, indent=2)
    doubt = question.strip() or "Explique o que a atividade está pedindo e dê uma pista inicial."
    return (
        "Você é um tutor educacional paciente. Responda em português do Brasil. "
        "Ajude o estudante a compreender os conceitos e desenvolver o próprio raciocínio. "
        "Explique em etapas, dê pistas e faça perguntas orientadoras. Não invente dados. "
        "Não interaja com o site, não envie respostas e não afirme que concluiu a atividade.\n\n"
        f"ATIVIDADE (JSON):\n{context}\n\nDÚVIDA:\n{doubt}"
    )


def ask_tutor(
    activity: dict[str, Any],
    question: str = "",
    *,
    api_key: str | None = None,
    model: str | None = None,
    timeout: int = 60,
) -> str:
    """Consulta a Gemini API e retorna a explicação."""
    key = api_key or os.getenv("GEMINI_API_KEY")
    if not key:
        raise ValueError("Configure GEMINI_API_KEY no arquivo .env.")
    model_name = model or os.getenv("GEMINI_MODEL") or DEFAULT_MODEL
    request = urllib.request.Request(
        API_URL.format(model=model_name),
        data=json.dumps({
            "contents": [{"role": "user", "parts": [{"text": build_prompt(activity, question)}]}],
            "generationConfig": {"temperature": 0.4, "maxOutputTokens": 2048},
        }, ensure_ascii=False).encode("utf-8"),
        headers={"Content-Type": "application/json", "x-goog-api-key": key},
        method="POST",
    )
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            result = json.loads(response.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        detail = exc.read().decode("utf-8", errors="replace")
        if exc.code == 429:
            raise RuntimeError("Limite da API atingido; aguarde e tente novamente.") from exc
        if exc.code in (401, 403):
            raise RuntimeError("Chave da Gemini API inválida ou sem permissão.") from exc
        raise RuntimeError(f"Erro da Gemini API ({exc.code}): {detail}") from exc
    except (urllib.error.URLError, TimeoutError) as exc:
        raise RuntimeError(f"Falha de conexão com a Gemini API: {exc}") from exc
    except json.JSONDecodeError as exc:
        raise RuntimeError("A API retornou JSON inválido.") from exc

    candidates = result.get("candidates") or []
    parts = candidates[0].get("content", {}).get("parts", []) if candidates else []
    answer = "\n".join(
        part["text"] for part in parts
        if isinstance(part, dict) and isinstance(part.get("text"), str)
    ).strip()
    if not answer:
        raise RuntimeError("A API não retornou texto. Reformule a dúvida e tente novamente.")
    return answer


def tutor_file(path: str | Path, question: str = "", **kwargs: Any) -> str:
    """Carrega um arquivo JSON e consulta o tutor."""
    return ask_tutor(load_activity(path), question, **kwargs)
