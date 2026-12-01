"""Descoberta de seletores: abre uma página e lista elementos interativos."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from rich.console import Console
from rich.table import Table
from rich.text import Text

from .config import AutomationConfig
from .context import BrowserSession
from .steps import _absolute_url

INSPECT_JS = r"""() => {
  const nodes = Array.from(document.querySelectorAll(
    'a,button,input,select,textarea,[role="button"],[contenteditable="true"]'
  ));
  function xpath(el) {
    if (el.id) return `//*[@id="${el.id}"]`;
    const parts = [];
    let cur = el;
    while (cur && cur.nodeType === 1) {
      const tag = cur.tagName.toLowerCase();
      const siblings = cur.parentElement
        ? Array.from(cur.parentElement.children).filter(s => s.tagName.toLowerCase() === tag)
        : [];
      const idx = siblings.indexOf(cur) + 1;
      parts.unshift(idx > 1 ? `${tag}[${idx}]` : tag);
      cur = cur.parentElement;
    }
    return '/' + parts.join('/');
  }
  return nodes.map((el, i) => {
    const rect = el.getBoundingClientRect();
    const text = (el.innerText || el.value || el.getAttribute('aria-label') || '').trim();
    return {
      i,
      tag: el.tagName.toLowerCase(),
      type: el.getAttribute('type') || '',
      id: el.id || '',
      name: el.getAttribute('name') || '',
      placeholder: el.getAttribute('placeholder') || '',
      aria: el.getAttribute('aria-label') || '',
      text: text.slice(0, 80),
      href: el.getAttribute('href') || '',
      xpath: xpath(el),
      visible: rect.width > 0 && rect.height > 0,
    };
  }).filter(e => e.visible);
}"""


def inspect_page(
    session: BrowserSession,
    config: AutomationConfig,
    url: str | None,
    output: str = "inspecao",
) -> dict[str, Any]:
    console = Console()
    page = session.page
    target = _absolute_url(url or config.app.base_url or "about:blank", _ctx(config))

    console.print(f"[cyan]•[/cyan] Abrindo {target} ...")
    page.goto(target, wait_until="domcontentloaded")
    page.wait_for_timeout(int(config.app.slow_mo * 4 + 800))

    elements: list[dict[str, Any]] = page.evaluate(INSPECT_JS)

    artifacts = Path(config.app.artifacts_dir)
    artifacts.mkdir(parents=True, exist_ok=True)

    payload = {
        "url": page.url,
        "title": page.title(),
        "elements": elements,
    }
    (artifacts / f"{output}.json").write_text(
        json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    page.screenshot(path=str(artifacts / f"{output}.png"), full_page=True)
    (artifacts / f"{output}.html").write_text(page.content(), encoding="utf-8")

    table = Table(title=f"Elementos interativos — {page.title()}")
    table.add_column("#", justify="right", style="dim")
    table.add_column("tag")
    table.add_column("texto / placeholder")
    table.add_column("id / name")
    table.add_column("xpath sugerido")
    for el in elements:
        identity = " / ".join(filter(None, [el["id"], el["name"], el["aria"]]))
        label = el["text"] or el["placeholder"] or el["href"]
        table.add_row(
            Text(str(el["i"])),
            Text(el["tag"]),
            Text(label[:60]),
            Text(identity[:40]),
            Text(el["xpath"][:70]),
        )
    console.print(table)
    console.print(
        f"[green]✔[/green] Salvo em artifacts/{output}.json, .png e .html"
    )
    return payload


class _Ctx:
    """Adaptador mínimo para reusar _absolute_url sem um StepContext completo."""

    def __init__(self, config: AutomationConfig) -> None:
        self.config = config


def _ctx(config: AutomationConfig) -> _Ctx:
    return _Ctx(config)
