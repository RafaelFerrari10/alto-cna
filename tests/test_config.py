import pytest

from cna_automation.config import AutomationConfig, interpolate
from cna_automation.steps import resolve_locator, ROLE_RE


def test_load_and_interpolate(tmp_path, monkeypatch):
    path = tmp_path / "cfg.yaml"
    path.write_text(
        """
app:
  base_url: https://portal.example.com.br
tasks:
  t:
    steps:
      - action: goto
        url: ${base_url}/login
      - action: fill
        selector: placeholder=Senha
        value: "${env:SENHA_TESTE}"
""",
        encoding="utf-8",
    )
    monkeypatch.setenv("SENHA_TESTE", "123")
    cfg = AutomationConfig.load(path)
    assert cfg.app.locale == "pt-BR"
    assert interpolate("${base_url}/x", cfg) == "https://portal.example.com.br/x"
    assert interpolate("${env:SENHA_TESTE}", cfg) == "123"
    with pytest.raises(ValueError):
        interpolate("${NAO_EXISTE}", cfg)


def test_role_regex():
    assert ROLE_RE.match('role=button[name="Entrar"]').groups() == ("button", "Entrar")
    assert ROLE_RE.match("role=link").groups() == ("link", None)
