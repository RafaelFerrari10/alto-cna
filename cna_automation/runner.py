"""Orquestração das tarefas e geração de relatórios."""

from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from rich.console import Console
from rich.markup import escape

from .config import AutomationConfig
from .context import BrowserSession
from .hooks import HOOKS
from .steps import StepContext, StepResult, execute_step


class Runner:
    def __init__(self, config: AutomationConfig, session: BrowserSession) -> None:
        self.config = config
        self.session = session
        self.console = Console()
        self.all_results: list[dict[str, Any]] = []

    def log(self, message: str) -> None:
        self.console.print(f"[cyan]•[/cyan] {escape(message)}")

    def screenshot(self, name: str) -> str:
        import re

        safe = re.sub(r"[^a-zA-Z0-9_-]", "-", name)
        path = Path(self.config.app.artifacts_dir) / f"{safe}.png"
        path.parent.mkdir(parents=True, exist_ok=True)
        self.session.page.screenshot(path=str(path), full_page=True)
        return str(path)

    def call_hook(self, name: str, **kwargs: Any) -> str:
        hook = HOOKS.get(name)
        if hook is None:
            raise ValueError(
                f"Hook '{name}' não registrado. Disponíveis: {', '.join(HOOKS)}"
            )
        return hook(self, **kwargs)

    def run_task(self, name: str) -> list[StepResult]:
        task = self.config.tasks.get(name)
        if task is None:
            raise ValueError(
                f"Tarefa '{name}' não existe. Disponíveis: {', '.join(self.config.tasks)}"
            )

        self.console.print(
            f"[cyan]•[/cyan] tarefa [bold]{escape(name)}[/bold] "
            f"— {escape(task.description)}"
        )
        ctx = StepContext(
            page=self.session.page, config=self.config, runner=self
        )

        for step in task.steps:
            result = execute_step(step, ctx)
            ctx.results.append(result)
            icon = "✔" if result.ok else "✖"
            style = "green" if result.ok else "red"
            self.console.print(
                f"  [{style}]{icon} {step.action}[/{style}] "
                f"{escape(result.detail)} {escape(result.error or '')}"
            )
            self.all_results.append(
                {
                    "task": name,
                    "action": result.action,
                    "ok": result.ok,
                    "detail": result.detail,
                    "error": result.error,
                    "at": datetime.now(timezone.utc).isoformat(),
                }
            )
            if not result.ok:
                self.log("Execução interrompida por falha. Veja os screenshots em artifacts/.")
                break

        return ctx.results

    def write_report(self) -> str:
        path = Path(self.config.app.artifacts_dir) / "relatorio.json"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(
            json.dumps(self.all_results, ensure_ascii=False, indent=2),
            encoding="utf-8",
        )
        return str(path)
