"""CLI: cna doctor | inspect | login | run | list"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

from rich.console import Console

from .config import AutomationConfig
from .context import BrowserSession
from .inspector import inspect_page
from .runner import Runner

DEFAULT_CONFIG = "config/cna_example.yaml"


def _load(path: str) -> AutomationConfig:
    return AutomationConfig.load(path)


def _session(config: AutomationConfig, args: argparse.Namespace) -> BrowserSession:
    if getattr(args, "headless", False):
        config.app.headless = True
    return BrowserSession(config, keep_open=getattr(args, "keep_open", False))


def cmd_doctor(args: argparse.Namespace) -> int:
    console = Console()
    console.print("[cyan]•[/cyan] Verificando ambiente...")
    try:
        from playwright.sync_api import sync_playwright

        with sync_playwright() as pw:
            path = Path(pw.chromium.executable_path)
            import os

            custom = os.getenv("CNA_CHROMIUM_PATH", "")
            if custom:
                path = Path(custom)
            console.print(f"Chromium: {path}")
            if not path.exists():
                console.print(
                    "[yellow]![/yellow] Navegador não instalado. Rode: "
                    "[bold]playwright install chromium[/bold] "
                    "ou defina CNA_CHROMIUM_PATH."
                )
                return 1
    except Exception as exc:  # noqa: BLE001
        console.print(f"[red]✖[/red] Playwright indisponível: {exc}")
        console.print("Instale com: pip install -r requirements.txt")
        return 1
    console.print("[green]✔[/green] Ambiente OK")
    return 0


def cmd_inspect(args: argparse.Namespace) -> int:
    config = _load(args.config)
    with _session(config, args) as session:
        inspect_page(session, config, args.url, args.output)
    return 0


def cmd_login(args: argparse.Namespace) -> int:
    config = _load(args.config)
    if args.reset:
        BrowserSession(config).clear_state()
        Console().print("[yellow]Sessão anterior removida.[/yellow]")
    with _session(config, args) as session:
        runner = Runner(config, session)
        runner.run_task(args.task)
        report = runner.write_report()
        Console().print(f"[green]✔[/green] Relatório: {report}")
    return 0


def cmd_run(args: argparse.Namespace) -> int:
    config = _load(args.config)
    tasks = [args.task] if args.task else list(config.tasks)
    with _session(config, args) as session:
        runner = Runner(config, session)
        for task in tasks:
            try:
                runner.run_task(task)
            except ValueError as exc:
                Console().print(f"[red]✖[/red] {exc}")
                return 2
        report = runner.write_report()
        Console().print(f"[green]✔[/green] Relatório: {report}")
    return 0


def cmd_list(args: argparse.Namespace) -> int:
    config = _load(args.config)
    console = Console()
    console.print("[cyan]•[/cyan] Tarefas disponíveis:")
    for name, task in config.tasks.items():
        console.print(f"  [bold]{name}[/bold] — {task.description} ({len(task.steps)} etapas)")
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="cna",
        description="Automação configurável de tarefas repetitivas (Playwright).",
    )
    parser.add_argument("--config", default=DEFAULT_CONFIG, help="Caminho do YAML")
    sub = parser.add_subparsers(dest="command", required=True)

    p_doctor = sub.add_parser("doctor", help="Verifica instalação do Playwright")
    p_doctor.set_defaults(func=cmd_doctor)

    p_inspect = sub.add_parser("inspect", help="Lista elementos interativos de uma URL")
    p_inspect.add_argument("--url", help="URL absoluta ou relativa à base_url")
    p_inspect.add_argument("--output", default="inspecao")
    p_inspect.add_argument("--headless", action="store_true")
    p_inspect.set_defaults(func=cmd_inspect)

    p_login = sub.add_parser("login", help="Executa a tarefa de login e salva a sessão")
    p_login.add_argument("--task", default="login")
    p_login.add_argument("--reset", action="store_true", help="Descarta a sessão salva")
    p_login.add_argument("--headless", action="store_true")
    p_login.add_argument("--keep-open", action="store_true")
    p_login.set_defaults(func=cmd_login)

    p_run = sub.add_parser("run", help="Executa uma tarefa (ou todas)")
    p_run.add_argument("--task", help="Nome da tarefa no YAML")
    p_run.add_argument("--headless", action="store_true")
    p_run.add_argument("--keep-open", action="store_true")
    p_run.set_defaults(func=cmd_run)

    p_list = sub.add_parser("list", help="Lista tarefas configuradas")
    p_list.set_defaults(func=cmd_list)

    return parser


def main() -> int:
    parser = build_parser()
    args = parser.parse_args()
    try:
        return int(args.func(args))
    except (FileNotFoundError, ValueError) as exc:
        Console().print(f"[red]✖[/red] {exc}")
        return 2
    except KeyboardInterrupt:
        Console().print("\n[yellow]Interrompido.[/yellow]")
        return 130


if __name__ == "__main__":
    sys.exit(main())
