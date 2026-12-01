"""Gerenciamento do navegador e da sessão persistente."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from playwright.sync_api import sync_playwright

from .config import AutomationConfig


class BrowserSession:
    """Context manager para Chromium com sessão persistente em storage_state."""

    def __init__(self, config: AutomationConfig, keep_open: bool = False) -> None:
        self.config = config
        self.keep_open = keep_open
        self._playwright: Any = None
        self.browser: Any = None
        self.context: Any = None
        self.page: Any = None

    def __enter__(self) -> "BrowserSession":
        app = self.config.app
        self._playwright = sync_playwright().start()
        launch_options: dict[str, Any] = {
            "headless": app.headless,
            "slow_mo": app.slow_mo,
            "args": ["--disable-blink-features=AutomationControlled"],
        }
        if app.executable_path:
            launch_options["executable_path"] = app.executable_path
        self.browser = self._playwright.chromium.launch(**launch_options)

        options: dict[str, Any] = {
            "viewport": app.viewport,
            "device_scale_factor": app.device_scale_factor,
            "is_mobile": app.is_mobile,
            "has_touch": app.has_touch,
            "locale": app.locale,
            "timezone_id": app.timezone_id,
        }
        state = Path(app.storage_state)
        if state.exists():
            options["storage_state"] = str(state)

        self.context = self.browser.new_context(**options)
        self.context.set_default_timeout(app.default_timeout)
        self.page = self.context.new_page()
        return self

    def __exit__(self, exc_type: Any, exc: Any, tb: Any) -> None:
        if exc_type is None:
            self.save_state()
        if self.keep_open:
            input("Navegador aberto. Pressione ENTER para fechar...")
        self.context.close()
        self.browser.close()
        self._playwright.stop()

    def save_state(self) -> None:
        state = Path(self.config.app.storage_state)
        state.parent.mkdir(parents=True, exist_ok=True)
        self.context.storage_state(path=str(state))

    def clear_state(self) -> None:
        state = Path(self.config.app.storage_state)
        if state.exists():
            state.unlink()
