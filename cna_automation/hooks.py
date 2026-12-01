"""Pontos de extensão para lógica específica do seu fluxo.

O framework não envia respostas de exercícios avaliativos automaticamente.
Ele pode navegar, abrir, coletar enunciados e registrar evidências.
"""

from __future__ import annotations

import json
import re
from datetime import datetime, timezone
from pathlib import Path
from typing import TYPE_CHECKING, Any, Callable

if TYPE_CHECKING:
    from playwright.sync_api import Page

    from .runner import Runner


WRITING_RE = re.compile(
    r"writing|escrita|redação|redacao|essay|composition|open.?ended|dissertativ",
    re.I,
)
INTRO_RE = re.compile(
    r"i'?m ready to start|ready to start|start|começar|iniciar", re.I
)


def _safe_name(value: str) -> str:
    value = re.sub(r"[^a-zA-Z0-9_-]+", "-", value.strip().lower())
    value = re.sub(r"-{2,}", "-", value)
    return value.strip("-")[:80] or "item"


def _is_writing(title: str, body: str, inputs: list[dict[str, Any]]) -> bool:
    if WRITING_RE.search(title):
        return True
    # Heurística conservadora: campo de texto longo sem alternativas objetivas
    # costuma indicar produção escrita.
    for inp in inputs:
        if inp.get("tag") == "TEXTAREA":
            return True
        if inp.get("ce") and len((inp.get("text") or "")) == 0:
            return True
    return bool(WRITING_RE.search(body[:300]))


def _extract_current_activity(page: "Page") -> dict[str, Any]:
    return page.evaluate(
        """() => {
          const text = (el) => (el?.innerText || '').trim();
          const all = (sel) => [...document.querySelectorAll(sel)];
          const title = text(document.querySelector('[data-sel="breadcrumb-title"]'))
            || text(document.querySelector('h1,h2,h3'));
          const instruction = text(document.querySelector('[data-sel="instruction"]'));
          const prompt = text(document.querySelector('[data-sel="question-prompt"], [data-sel="prompt"]'));
          const choices = all('[data-sel="choices-item"]').map(e => text(e)).filter(Boolean);
          const markdown = all('[data-sel="markdown-text"]').map(e => text(e)).filter(Boolean);
          const inputs = all('input[type="text"],input:not([type]),textarea,[contenteditable="true"]').map(e => ({
            tag: e.tagName,
            type: e.type || '',
            placeholder: e.placeholder || '',
            name: e.name || '',
            contentEditable: !!e.isContentEditable,
            value: e.value || '',
            text: (e.innerText || '').trim().slice(0, 200),
          }));
          const body = text(document.querySelector('[data-sel="feedback-overlay"]'))
            || text(document.querySelector('[data-sel="activities"]'));
          return { title, instruction, prompt, choices, markdown, inputs, body: body.slice(0, 4000) };
        }"""
    )


def extract_objective_activities(runner: "Runner", page: "Page", **kwargs: Any) -> str:
    """Percorre atividades da lição atual, extrai as objetivas e pula escrita.

    Não clica em "Verificar resposta"/"Submit" e não envia respostas.
    """
    out_dir = Path(runner.config.app.artifacts_dir) / "questoes"
    out_dir.mkdir(parents=True, exist_ok=True)

    nav = page.locator('[data-sel="activity-navigation-button"]')
    total = nav.count()
    if total == 0:
        runner.log("Nenhuma atividade encontrada na navegação lateral.")
        return "0 atividades"

    report: list[dict[str, Any]] = []
    writing: list[dict[str, Any]] = []

    for i in range(total):
        label = nav.nth(i).inner_text().replace("\n", " ").strip()
        nav.nth(i).evaluate("e => e.click()")
        page.wait_for_timeout(1800)

        # Alguns itens exibem um gate "I'm ready to start!" como choices-item.
        # Clicar pode ser interpretado como seleção; então só registramos e seguimos.
        data = _extract_current_activity(page)
        title = data.get("title") or label
        choices = data.get("choices") or []
        is_intro_gate = len(choices) == 1 and bool(INTRO_RE.search(choices[0]))

        if is_intro_gate:
            entry = {
                "index": i,
                "label": label,
                "title": title,
                "status": "intro",
                "instruction": data.get("instruction"),
                "choices": choices,
                "url": page.url,
            }
            report.append(entry)
            (out_dir / f"{i:02d}-{_safe_name(title)}.json").write_text(
                json.dumps(entry, ensure_ascii=False, indent=2), encoding="utf-8"
            )
            runner.log(f"[{i+1}/{total}] Intro/gate: {title}")
            continue

        is_write = _is_writing(title, data.get("body", ""), data.get("inputs") or [])
        status = "escrita_pulada" if is_write else "objetiva_extraida"
        entry = {
            "index": i,
            "label": label,
            "title": title,
            "status": status,
            "instruction": data.get("instruction"),
            "prompt": data.get("prompt"),
            "choices": choices,
            "markdown": data.get("markdown"),
            "inputs": data.get("inputs"),
            "body": data.get("body"),
            "url": page.url,
            "extracted_at": datetime.now(timezone.utc).isoformat(),
        }

        file = out_dir / f"{i:02d}-{_safe_name(title)}.json"
        file.write_text(json.dumps(entry, ensure_ascii=False, indent=2), encoding="utf-8")
        try:
            page.screenshot(
                path=str(out_dir / f"{i:02d}-{_safe_name(title)}.png"),
                full_page=True,
            )
        except Exception:  # noqa: BLE001
            pass

        if is_write:
            writing.append(entry)
            runner.log(f"[{i+1}/{total}] Escrita (pulado): {title}")
        else:
            report.append(entry)
            runner.log(f"[{i+1}/{total}] Extraída: {title}")

    summary = {
        "url": page.url,
        "total": total,
        "extraidas": len([r for r in report if r.get("status") == "objetiva_extraida"]),
        "intros": len([r for r in report if r.get("status") == "intro"]),
        "escrita_puladas": len(writing),
        "arquivos": str(out_dir),
        "escritas": [{"index": w["index"], "title": w["title"]} for w in writing],
    }
    (out_dir / "resumo.json").write_text(
        json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    runner.log(
        f"Resumo: {summary['extraidas']} objetivas extraídas, "
        f"{summary['escrita_puladas']} de escrita puladas. Veja {out_dir}/resumo.json"
    )
    return json.dumps(summary, ensure_ascii=False)


def on_exercise_loaded(runner: "Runner", page: "Page", **kwargs: Any) -> str:
    """Compatibilidade: abre a extração da lição atual."""
    return extract_objective_activities(runner, page, **kwargs)


HOOKS: dict[str, Callable[..., str]] = {
    "on_exercise_loaded": on_exercise_loaded,
    "extract_objective_activities": extract_objective_activities,
}
