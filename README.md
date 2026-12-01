# Automação CNA (esqueleto configurável)

Framework em **Python + Playwright** para automatizar tarefas repetitivas de navegação no portal CNA. Tudo o que é específico do site (URLs, seletores, ordem dos passos) fica no YAML — você não precisa mexer no código para ajustar o fluxo.

> **Importante:** este projeto não resolve nem responde exercícios avaliativos automaticamente. Ele navega, abre atividades, coleta dados e registra evidências. A lógica de interação com o conteúdo fica no hook `on_exercise_loaded`, que você implementa conforme o seu caso (estudo pessoal, QA/homologação, etc.).

## Estrutura

```
cna/
├── config/cna_example.yaml   # fluxos declarativos (edite aqui)
├── cna_automation/
│   ├── cli.py                # comandos
│   ├── config.py             # validação + variáveis ${...}
│   ├── context.py            # navegador + sessão persistente
│   ├── steps.py              # executor das actions
│   ├── runner.py             # orquestração e relatório
│   ├── inspector.py          # descoberta de seletores
│   └── hooks.py              # extensão para lógica específica
├── artifacts/                # screenshots, JSON, HTML (gerado)
└── .state/state.json         # sessão logada (gerado, não versionar)
```

## Instalação

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
playwright install chromium
cp .env.example .env      # preencha CNA_BASE_URL, CNA_USERNAME, CNA_PASSWORD
```

Verifique: `python -m cna_automation.cli doctor` (ou `cna doctor` se instalou o pacote).

Se você já tem um Chromium instalado em outro caminho, defina `CNA_CHROMIUM_PATH=/caminho/para/chrome` no `.env` (ou no ambiente) para reaproveitá-lo.

## Como usar

```bash
# 1) descobrir seletores de uma tela (gera artifacts/inspecao.json/.png/.html)
python -m cna_automation.cli inspect --url /login

# 2) logar e salvar a sessão
python -m cna_automation.cli login --keep-open

# 3) executar uma tarefa específica
python -m cna_automation.cli run --task abrir_exercicios

# 4) executar todas as tarefas do YAML, sem janela
python -m cna_automation.cli run --headless

# listar tarefas
python -m cna_automation.cli list
```

Sempre que precisar resetar o login: `python -m cna_automation.cli login --reset`.

## Actions disponíveis no YAML

| action | campos principais | o que faz |
|---|---|---|
| `goto` | `url` | navega (relativa ou absoluta; `${base_url}` é resolvido) |
| `fill` | `selector`, `value` ou `value_env` | preenche campo |
| `click` / `click_first` / `click_text` | `selector` / `text`, `index` | clica |
| `click_until_visible` | `selector`, `condition_selector` | clica em cada item até o alvo aparecer (útil para livros sem atividades) |
| `press` | `selector`, `value` (tecla) | pressiona tecla |
| `select_option` | `selector`, `value` (label) | seleciona opção |
| `wait_for` | `selector`, `value` (state) | aguarda elemento |
| `wait_for_url` | `pattern` (glob) | aguarda redirect |
| `sleep` | `value` (ms) | pausa |
| `extract_text` | `selector`, `save_as` | lê texto |
| `extract_all` | `selector`, `attribute?`, `save_as` | lê vários elementos |
| `screenshot` | `name` | captura tela cheia |
| `assert_visible` | `selector` | falha se não estiver visível |
| `scroll` | `selector` | rola até o elemento |
| `if_visible` | `selector`, `steps` | executa passos aninhados se visível |
| `loop` | `times`, `steps` | repete passos aninhados |
| `run_task` | `task` | chama outra tarefa |
| `hook` | `hook` | chama função em `hooks.py` |
| `log` | `note` | escreve no console |

### Formatos de seletor

Além de CSS puro, o resolver aceita prefixos legíveis:

```yaml
selector: 'role=button[name="Entrar"]'
selector: 'label=E-mail'
selector: 'placeholder=Senha'
selector: 'text=Matrícula'
selector: 'xpath=//div[@class="card"]'
selector: '.activity-card'
```

Use `cna inspect` para obter uma tabela com tag, texto, id/name e xpath sugerido de todos os elementos visíveis.

### Variáveis

- `${base_url}` → `app.base_url` ou `CNA_BASE_URL` do `.env`
- `${NOME}` / `${env:NOME}` → variável de ambiente
- `value_env: NOME` → lê direto do ambiente (ideal para senha)

Nunca coloque credenciais no YAML: elas vão no `.env`, que está no `.gitignore`.

## Sessão e segurança

- O login é salvo em `.state/state.json` (cookies + localStorage). Sempre rode `login` antes das outras tarefas.
- A sessão é reaproveitada nas execuções seguintes; se o site exigir login a cada acesso, aumente `default_timeout` ou adicione `assert_visible` no início da tarefa.
- Screenshots e dados ficam em `artifacts/` — confira antes de compartilhar, podem conter dados pessoais.

## Atalho na tela inicial (Android)

O bridge do dispositivo não consegue criar ícones no launcher diretamente. A alternativa é um **PWA**: o ícone salvo na tela inicial abre a página e dispara a automação.

```bash
python -m cna_automation.web_trigger --port 8765 --open-device
```

O comando imprime uma URL com token e, com `--open-device`, já a abre no celular. No navegador do celular, use **⋮ → Adicionar à tela inicial** (ou “Instalar app”). Depois é só tocar no ícone **CNA Automação**.

- O fluxo `abrir_exercicios` abre o **CNA Quest 2** em `app.cna.com.br`, entra na lição e extrai as atividades objetivas para `artifacts/questoes/` (enunciado, alternativas, screenshot e `resumo.json`). Atividades de escrita são identificadas e puladas para você responder manualmente. O bot **não** marca alternativas nem clica em **Verificar resposta**.
- O servidor precisa estar rodando para o atalho funcionar (ele é quem executa o Playwright).
- Se `127.0.0.1` não funcionar no celular, troque pelo IP do dispositivo na URL exibida, mantendo o `?token=...`.
- O token evita que qualquer pessoa na rede dispare a automação. Opcionalmente defina `CNA_CONFIG=/caminho/config.yaml` para apontar outro arquivo de fluxos.

## E se for o app nativo (Android)?

O Playwright controla navegador, não APK. Se o "App CNA" for um aplicativo nativo, existem dois caminhos:

1. Use a versão **web/mobile-web** do portal no navegador (recomendado, já suportado aqui com `is_mobile: true`).
2. Troque o backend para **Appium** (ou automação via `adb`/Android device) mantendo o mesmo YAML de etapas — a camada `steps.py` precisaria de um adaptador.

Se você me passar a URL do portal ou um print/HTML de uma tela, eu ajusto os seletores do `cna_example.yaml` para o seu caso real.
