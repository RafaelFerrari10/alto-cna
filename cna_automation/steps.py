"""Executor das etapas declarativas definidas no YAML."""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import TYPE_CHECKING, Any
from urllib.parse import urljoin

from playwright.sync_api import Locator, Page

from .config import AutomationConfig, Step, interpolate

if TYPE_CHECKING:
    from .runner import Runner


ROLE_RE = re.compile(r'^role=([a-zA-Z]+)(?:\[name="?(.*?)"?\])?$')


@dataclass
class StepResult:
    action: str
    ok: bool
    detail: str = ""
    data: Any = None
    error: str | None = None


@dataclass
class StepContext:
    page: Page
    config: AutomationConfig
    runner: "Runner"
    results: list[StepResult] = field(default_factory=list)


def resolve_locator(page: Page, selector: str, exact: bool = False) -> Locator:
    """Traduz seletores amigáveis para localizadores do Playwright.

    Formatos aceitos:
      role=button[name="Entrar"], label=E-mail, placeholder=Senha,
      text=Matrícula, xpath=//div, css=.card, ou qualquer seletor CSS puro.
    """
    if selector.startswith("role="):
        match = ROLE_RE.match(selector)
        if not match:
            raise ValueError(f"Seletor de role inválido: {selector}")
        role, name = match.group(1), match.group(2)
        return page.get_by_role(role, name=name, exact=exact) if name else page.get_by_role(role)
    if selector.startswith("label="):
        return page.get_by_label(selector[6:], exact=exact)
    if selector.startswith("placeholder="):
        return page.get_by_placeholder(selector[12:], exact=exact)
    if selector.startswith("text="):
        return page.get_by_text(selector[5:], exact=exact)
    if selector.startswith(("xpath=", "css=")):
        return page.locator(selector)
    return page.locator(selector)


def _resolve_value(step: Step, ctx: StepContext) -> str | None:
    if step.value_env:
        import os

        raw = os.getenv(step.value_env)
        if raw is None:
            raise ValueError(f"Variável de ambiente ausente: {step.value_env}")
        return raw
    return interpolate(step.value, ctx.config)


def _absolute_url(url: str, ctx: StepContext) -> str:
    resolved = interpolate(url, ctx.config) or ""
    if resolved.startswith(("http://", "https://")):
        return resolved
    return urljoin(ctx.config.app.base_url.rstrip("/") + "/", resolved.lstrip("/"))


def _save(save_as: str, data: Any, ctx: StepContext) -> str:
    path = Path(ctx.config.app.artifacts_dir) / save_as
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    return str(path)


def execute_step(step: Step, ctx: StepContext) -> StepResult:
    """Executa uma única etapa e retorna o resultado (não lança para o loop)."""
    if not step.enabled:
        return StepResult(step.action, True, "etapa desabilitada")

    page = ctx.page
    action = step.action.lower()
    try:
        if action == "goto":
            url = _absolute_url(step.url or "", ctx)
            page.goto(url, wait_until="domcontentloaded")
            detail = url

        elif action == "fill":
            locator = resolve_locator(page, step.selector or "", step.exact).first
            locator.fill(_resolve_value(step, ctx) or "")
            detail = step.selector or ""

        elif action == "click":
            locator = resolve_locator(page, step.selector or "", step.exact)
            locator.nth(step.index).click(timeout=step.timeout)
            detail = f"{step.selector} [{step.index}]"

        elif action == "click_first":
            locator = resolve_locator(page, step.selector or "", step.exact)
            locator.first.click(timeout=step.timeout)
            detail = f"primeiro: {step.selector}"

        elif action == "click_until_visible":
            """Clica em cada item até que condition_selector apareça; volta se não aparecer."""
            items = resolve_locator(page, step.selector or "", step.exact)
            total = items.count()
            found = False
            for i in range(total):
                try:
                    items.nth(i).click(timeout=step.timeout)
                    page.wait_for_timeout(900)
                    condition = resolve_locator(
                        page, step.condition_selector or "", step.exact
                    ).first
                    if condition.is_visible():
                        found = True
                        detail = f"item {i} de {total}: {step.selector}"
                        break
                    page.go_back(wait_until="domcontentloaded")
                    page.wait_for_timeout(1200)
                except Exception:  # noqa: BLE001 - tenta o próximo item
                    try:
                        page.go_back(wait_until="domcontentloaded")
                        page.wait_for_timeout(800)
                    except Exception:  # noqa: BLE001
                        pass
            if not found:
                raise ValueError(
                    f"Nenhum item de '{step.selector}' levou a '{step.condition_selector}'"
                )
            return StepResult(action, True, detail)

        elif action == "click_text":
            target = step.text or step.selector or ""
            page.get_by_text(target, exact=step.exact).first.click(timeout=step.timeout)
            detail = f"texto: {target}"

        elif action == "press":
            locator = resolve_locator(page, step.selector or "", step.exact).first
            locator.press(_resolve_value(step, ctx) or "Enter")
            detail = step.selector or ""

        elif action == "select_option":
            locator = resolve_locator(page, step.selector or "", step.exact).first
            locator.select_option(label=_resolve_value(step, ctx) or "")
            detail = step.selector or ""

        elif action == "wait_for":
            locator = resolve_locator(page, step.selector or "", step.exact).first
            state = step.value or "visible"
            locator.wait_for(state=state, timeout=step.timeout)  # type: ignore[arg-type]
            detail = f"{step.selector} ({state})"

        elif action == "wait_for_url":
            page.wait_for_url(step.pattern or "**/*", timeout=step.timeout)
            detail = step.pattern or ""

        elif action == "sleep":
            page.wait_for_timeout(int(_resolve_value(step, ctx) or step.value or 500))
            detail = "espera"

        elif action == "extract_text":
            locator = resolve_locator(page, step.selector or "", step.exact).first
            data = locator.inner_text(timeout=step.timeout)
            path = _save(step.save_as, data, ctx) if step.save_as else None
            detail = path or str(data)[:120]
            return StepResult(action, True, detail, data=data)

        elif action == "extract_all":
            locator = resolve_locator(page, step.selector or "", step.exact)
            if step.attribute:
                data = locator.evaluate_all(
                    "(els, attr) => els.map(e => e.getAttribute(attr))", step.attribute
                )
            else:
                data = locator.all_inner_texts()
            path = _save(step.save_as, data, ctx) if step.save_as else None
            detail = path or f"{len(data)} itens"
            return StepResult(action, True, detail, data=data)

        elif action == "screenshot":
            name = step.name or f"passo-{len(ctx.results) + 1}"
            safe = re.sub(r"[^a-zA-Z0-9_-]", "-", name)
            path = Path(ctx.config.app.artifacts_dir) / f"{safe}.png"
            path.parent.mkdir(parents=True, exist_ok=True)
            page.screenshot(path=str(path), full_page=True)
            detail = str(path)
            return StepResult(action, True, detail, data=str(path))

        elif action == "assert_visible":
            locator = resolve_locator(page, step.selector or "", step.exact).first
            locator.wait_for(state="visible", timeout=step.timeout)
            detail = step.selector or ""

        elif action == "scroll":
            locator = resolve_locator(page, step.selector or "", step.exact).first
            locator.scroll_into_view_if_needed(timeout=step.timeout)
            detail = step.selector or ""

        elif action == "if_visible":
            locator = resolve_locator(page, step.selector or "", step.exact).first
            visible = locator.is_visible()
            if visible:
                for nested in step.steps:
                    ctx.results.append(execute_step(nested, ctx))
            detail = f"{step.selector} -> {'sim' if visible else 'nao'}"

        elif action == "loop":
            for _ in range(max(1, step.times)):
                for nested in step.steps:
                    result = execute_step(nested, ctx)
                    ctx.results.append(result)
                    if not result.ok:
                        return result
            detail = f"{step.times}x"

        elif action == "run_task":
            ctx.runner.run_task(step.task or "")
            detail = step.task or ""

        elif action == "hook":
            detail = ctx.runner.call_hook(step.hook or "", page=page, step=step)

        elif action == "log":
            detail = interpolate(step.note, ctx.config) or ""

        else:
            raise ValueError(f"Action desconhecida: {action}")

        return StepResult(action, True, detail)

    except Exception as exc:  # noqa: BLE001 - falha é registrada, não aborta silenciosamente
        try:
            path = Path(ctx.config.app.artifacts_dir) / f"erro-{len(ctx.results) + 1}.png"
            path.parent.mkdir(parents=True, exist_ok=True)
            page.screenshot(path=str(path), full_page=True)
            shot = str(path)
        except Exception:  # noqa: BLE001
            shot = "indisponível"
        return StepResult(
            action,
            False,
            f"{step.note or step.selector or ''} | screenshot: {shot}",
            error=f"{type(exc).__name__}: {exc}",
        )
