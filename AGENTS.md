# Guia para IAs: Shadowheart

Leia este arquivo **antes** de abrir qualquer código. Ele divide o projeto em módulos conceituais e diz quais arquivos e funções abrir para cada tipo de pedido. Abra só o que a tabela "Onde mexer" indicar para a sua tarefa.

## O que é

App Windows em Python que roda em segundo plano:
1. O usuário aperta um atalho.
2. O app tira um print de um trecho da tela.
3. O print vai para um LLM local com visão (llama.cpp, API compatível com OpenAI).
4. A resposta aparece num console com cabeçalho fixo e vai para um log por sessão.
5. O usuário pode fazer perguntas de acompanhamento sobre o último print.

- **Stack:** Python 3.15 (venv em `.venv`), Pillow, pystray, tkinter e ctypes Win32 (sem pywin32). HTTP via `urllib`. Sem framework de testes.
- **Idioma:** textos para o usuário, logs e comentários em **português do Brasil**. Comentários de código sem acento são aceitos.

## Mapa de arquivos

| Arquivo | Linhas | Papel |
|---|---|---|
| `Shadowheart.bat` | 9 | Ponto de entrada: `python -m shadowheart.console %*` (`--attach`, `--kill`) |
| `setup.bat`, `requirements.txt` | — | Cria o venv e instala `pillow` e `pystray` |
| `config/settings.json` | 36 | Configuração do usuário (atalhos, LLM, captura, servidor) |
| `.env` | — | Local, fora do git: senhas do rentry, chave da API e caminhos do modelo deste PC (`config.ENV_KEYS`). Criado sozinho; tem prioridade sobre o `settings.json` |
| `config/prompts.json` | 5 | Prompts do LLM: `system`, `user`, `followup` |
| `shadowheart/paths.py` | 18 | Todos os caminhos do projeto (constantes) |
| `shadowheart/config.py` | 41 | `DEFAULT_SETTINGS`, `load_settings()`, `load_prompts()` |
| `shadowheart/logger.py` | 44 | Formato e arquivo do log da sessão |
| `shadowheart/win.py` | 241 | Toda a camada Win32 via ctypes |
| `shadowheart/capture.py` | 110 | Captura de tela e seleção de região |
| `shadowheart/llm.py` | 91 | Cliente HTTP do LLM e montagem das mensagens |
| `shadowheart/rentry.py` | — | Publica cada resposta numa página do rentry.co (`settings.rentry`; exige `edit_code`) |
| `shadowheart/installer.py` | — | Instalação: baixa llama.cpp (Vulkan) e um dos 6 modelos (`MODELS`) para `Desktop\Shadowheart` e reescreve `settings.server` |
| `shadowheart/settings_catalog.py` | — | Parâmetros do menu Configurações (`SECTIONS`: rótulo, descrição, tipo). Nova opção editável: acrescente um `Param` aqui |
| `shadowheart/server.py` | 186 | Ciclo de vida do `llama-server` |
| `shadowheart/daemon.py` | 367 | Processo de fundo: orquestra tudo |
| `shadowheart/console.py` | 326 | Janela CMD: cabeçalho, logs ao vivo, linha de pergunta |
| `tools/make_icon.py` | 28 | Gera `assets/ninja_white.png/.ico` a partir de `ninja_source.png` |

Pastas geradas em tempo de execução (não edite): `logs/`, `captures/`, `runtime/`, `.venv/`. `server/llama.cpp/` são binários oficiais do llama.cpp (b13132 Vulkan): não altere.

## Arquitetura em 1 minuto

Dois processos:

```
Shadowheart.bat → console.py (janela CMD, descartável)
                    │ inicia (pythonw, sem janela)            ▲ lê o log do arquivo (tail)
                    ▼                                          │
                  daemon.py (fundo, instância única) ──escreve──┘ logs/Sessao_..._Log_de_execucao.txt
                    ├─ inicia/encerra server/llama.cpp/llama-server.exe (sem janela, Job Object)
                    └─ escuta IPC 127.0.0.1 (porta e chave em runtime/daemon.json) ◄── perguntas do console
```

- **O log é o barramento daemon → console.** O console não recebe eventos: ele lê o arquivo de log e interpreta linhas por regex. **Mudar o texto de certas mensagens de log quebra o console** (ver "Contratos").
- **IPC console → daemon:** `multiprocessing.connection` com `authkey`. Hoje há uma única mensagem: `{"type": "followup", "print": n, "question": q}`.
- **`runtime/daemon.json`** (estado da sessão): `pid`, `mode`, `log`, `session`, `hotkey`, `started`, `ipc_port`, `ipc_key`. Escrito por `Daemon._write_state` e lido por `console.read_state`.

### Threads do daemon (`daemon.py`)

| Thread | Função | Regra |
|---|---|---|
| Tk (principal) | `root.mainloop` + `_pump` a cada 50 ms | Única que pode mexer em Tk (overlay). Consome a fila `self.events` (`"capture"`, `"console"`, `"kill"`) |
| `llm-worker` | `_worker` | Consome a fila `self.jobs`: `("print", n, img)` → `_process`, `("followup", n, pergunta)` → `_followup`. Uma tarefa por vez |
| `startup` | `_startup_checks` | Sobe o servidor e resolve o modelo; ao terminar, sinaliza `self.ai_checked` |
| `ipc` | `_ipc_loop` → `_on_ipc` | Valida e enfileira perguntas |
| `kill-signal` | `_wait_kill_signal` | Espera o evento nomeado `Local\ShadowheartKill` (usado por `--kill`) |
| bandeja | pystray `run_detached` | Os itens do menu só fazem `self.events.put(...)` |
| atalho | `win.HotkeyListener` ou `win.ShiftTapListener` | O callback só faz `self.events.put("capture")` |

**Regra de ouro:** threads que não são a do Tk nunca chamam Tk. Elas sempre se comunicam por `self.events` ou `self.jobs`.

## Módulos conceituais e onde mexer

### 1. Gatilho / atalhos
- **Arquivos:** `win.py` (`parse_hotkey`, `VK_CODES`, `MODIFIERS`, `HotkeyListener`, `ShiftTapListener`) e `daemon.py` (`_start_hotkey`).
- **Config:** `hotkey` (modo visível), `hotkey_incognito` (modo incógnito; `"shift"` ativa o toque isolado), `shift_tap_max_ms`.
- **Nova tecla:** acrescente em `win.VK_CODES`.
- **Novo tipo de gatilho:** uma classe `threading.Thread` em `win.py` com os atributos `ready` (Event), `ok` e `stop()`, no mesmo formato das existentes, escolhida em `_start_hotkey`.

### 2. Captura de tela
- **Arquivos:** `capture.py` e `daemon.py` (`_on_capture`, `_on_corner`, `_on_region_selected`, `_take`).
- **Modo visível:** `SelectionOverlay`, uma janela Tk translúcida onde o usuário arrasta a caixa.
- **Modo incógnito:** depende de `capture.incognito_region` na config.
  - `"corners"` (padrão): `CornerSelector`, dois toques do atalho.
  - `"monitor"`, `"all"`, `"last"` ou `[x, y, w, h]`: via `capture.incognito_region()`.
- **Todo print passa por `Daemon._take`**, que incrementa `print_count`, registra no log e enfileira o job. Uma nova forma de capturar só precisa chamar `_take(region, descrição)` na thread do Tk.
- Coordenadas em pixels físicos: o processo é DPI-aware via `win.set_dpi_aware`.

### 3. IA / LLM
- **Arquivos:** `llm.py` e `daemon.py` (`_ensure_ai`, `_process`, `_followup`, `_llm_cfg`).
- **Mensagens:** `initial_messages()` monta system + imagem; `followup_message()` monta a pergunta de acompanhamento.
- **Envio:** `chat(cfg, messages, model)` remove `<think>` da resposta e devolve `(texto, usage)`.
- **Conversa:** `Daemon.conversation = {"print": n, "turns": k, "messages": [...]}`. Só o print mais recente tem conversa; um print novo a substitui.
- **Mudar o comportamento das respostas:** edite `config/prompts.json`, sem código. Ele é relido a cada print.
- **Outro provedor ou parâmetro da API:** `llm.chat` (payload) e `settings.llm`.

### 4. Servidor local (llama.cpp)
- **Arquivo:** `server.py`, classe `LocalServer`.
- **Métodos:**
  - `command()`: monta a linha de comando a partir de `settings.server`.
  - `start()`: sobe o processo sem janela, coloca-o num Job Object (morre junto com o daemon) e espera `/models`.
  - `stop()`.
  - `last_stats()`: lê velocidade e taxa de aceitação do MTP no log do servidor.
- **Nova flag do llama-server:** use `settings.server.extra_args`, ou crie uma chave nova em `settings.server` e trate-a em `command()`.
- O log bruto do servidor vai para `logs/<sessão>_llama-server.txt`.

### 5. Log
- **Arquivo:** `logger.py`.
- **Formato:** `[Info|Warning|Error] [HH:MM:SS] mensagem`; detalhes em linhas extras, com recuo de 4 espaços.
- **Nome do arquivo:** `Sessao_DD_MM_YYYY_HH_MM_Log_de_execucao.txt`, gerado por `session_name()` e `new_log_path()`.
- **Uso:** sempre `self.log.info/warning/error(msg, details=None)`. Não use `print`: o daemon roda sem console.

### 6. Console (CMD)
- **Arquivo:** `console.py`.
- **`Screen`:**
  - Cabeçalho: `header`, `NINJA`, `FONT`, `TITLE_*`.
  - Linhas de log com cores: `_print`, `LEVEL_COLOR`, `BOLD_RE`, blocos de código.
  - Região de rolagem e linha de pergunta no rodapé: `redraw`, `_emit`, `draw_input`, `can_ask`.
- **Fluxo:**
  - `main` → `main_menu` (Selecionar modo / Instalação / Configurações → `settings_flow`, menu com setas via `menu`) → `ask_mode` → `start_daemon` → `follow`, que lê o log com tail e chama `read_keys` / `submit`.
  - `--attach` conecta a uma sessão existente.
  - Esc duas vezes (linha vazia) encerra a sessão (`send_kill` → `stop_session`) e volta para `ask_mode`.
  - `--kill` dispara o evento nomeado.
- **Truques de terminal:** usa ANSI/VT. A região de rolagem vai de `top` até `rows-1`, e a última linha é a de pergunta. A posição dos logs é salva e restaurada com `ESC 7` / `ESC 8`.

### 7. Ciclo de vida, bandeja e encerramento
- **Arquivo:** `daemon.py`.
- **Funções:**
  - `run`: ordem de inicialização.
  - `_start_tray`: itens do menu.
  - `_open_console`.
  - `_kill`: para o atalho e o servidor, apaga `runtime/daemon.json` e termina com `os._exit`.
  - `main`.
- **Instância única:** `win.SingleInstance("Local\ShadowheartDaemon")`. Se já houver uma, sai com código 3, e o console trata isso como "já está rodando".
- **Novo item na bandeja:** `pystray.MenuItem(..., lambda: self.events.put("nome"))` mais um `elif` em `_pump`.

## Onde mexer (pedido → arquivos)

| Pedido | Abra só |
|---|---|
| Mudar o tom ou formato das respostas | `config/prompts.json` |
| Trocar o modelo ou parâmetros de carga | `config/settings.json` (`server`) |
| Novo atalho ou tecla | `win.py` (`VK_CODES`/listeners), `daemon._start_hotkey` |
| Novo jeito de escolher a região | `capture.py`, `daemon._on_capture` |
| Pós-processar o print (redimensionar, recortar, OCR) | `daemon._take` ou `llm.image_to_data_url` |
| Fazer algo com cada resposta (salvar, copiar, notificar) | `daemon._process` / `daemon._followup`, logo após `llm.chat` |
| Nova opção de configuração | `config.DEFAULT_SETTINGS` + `config/settings.json` + quem a usa + `settings_catalog.SECTIONS` (se for senha ou caminho deste PC, também `config.ENV_KEYS`) |
| Novo item no menu da bandeja | `daemon._start_tray` + `daemon._pump` |
| Nova mensagem console → daemon | `daemon._on_ipc` + `console.submit` (ou função irmã) |
| Mudar o visual do console | `console.Screen` (`header`, `_print`, `draw_input`) |
| Nova informação no cabeçalho | `daemon._write_state` (estado) + `console.Screen._info_line` |
| Flag nova do llama-server | `server.LocalServer.command` |
| Métricas de desempenho | `server.LocalServer.last_stats` |

## Contratos que não podem quebrar

1. **Linhas de log interpretadas pelo console** (`console.py`). Se mudar o texto, ajuste a regex correspondente:
   - `LOG_RE`: formato geral `[Nível] [HH:MM:SS] ...`.
   - `TAKEN_RE`: `O print {n} foi tirado` (em `daemon._take`).
   - `ANSWER_RE`: `Resposta do print {n} ` (em `daemon._process`).
2. **`runtime/daemon.json`:** campos lidos pelo console (`pid`, `log`, `mode`, `hotkey`, `session`, `ipc_port`, `ipc_key`). O console encontra a sua sessão comparando o campo `log`, não o `pid`, porque o `pythonw` do venv relança o processo com outro PID.
3. **Nomes Win32:** o mutex `Local\ShadowheartDaemon` e o evento `Local\ShadowheartKill` são compartilhados entre console e daemon.
4. **Somente a thread do Tk toca em Tk.**
5. **`config.DEFAULT_SETTINGS` espelha `config/settings.json`.** Os dois são mesclados, e chaves novas precisam de valor padrão.
6. **`load_settings()` e `load_prompts()` são relidos a cada print:** não guarde valores deles em cache no `__init__` se eles precisarem mudar sem reiniciar.

## Como testar

Não há suíte de testes. Para validar:

- **Compilar:** `.venv\Scripts\python.exe -m compileall -q shadowheart`
- **Rodar o daemon direto:**
  ```
  .venv\Scripts\pythonw.exe -m shadowheart.daemon --mode incognito --log logs\Sessao_TESTE_Log_de_execucao.txt
  ```
  Depois leia o log. Use `TESTE` no nome e apague `logs/*TESTE*` e `captures/*TESTE*` ao final.
- **Encerrar:** `Shadowheart.bat --kill`.
- **Antes de iniciar um daemon de teste**, confira se `runtime/daemon.json` existe: se existir, o usuário tem uma sessão aberta, e ela não deve ser derrubada.
- **Carga do modelo:** o servidor leva 10 a 60 s para carregar. Para testar sem GPU, aponte `llm.base_url` para um servidor falso compatível com OpenAI e deixe `server.autostart` como `false`.
- **Teclas e mouse sintéticos:** `keybd_event` / `SetCursorPos` via ctypes, para testar atalhos.

## Convenções

- **Portabilidade:** caminhos no `settings.json` passam por `paths.resolve_path` (relativos à pasta do projeto ou `{desktop}/...`); grave-os com `paths.portable_path`. O `Shadowheart.bat` chama o `setup.bat`, que recria o `.venv` se ele veio de outro PC. Para copiar o projeto, deixe de fora `.venv`, `logs`, `captures` e `runtime`.

- Funções privadas com `_`. Type hints em tudo. Sem dependências novas sem necessidade: prefira ctypes a pywin32.
- Mensagens ao usuário em pt-BR, curtas, dizendo o que aconteceu e o que fazer.
- Erros nunca derrubam o daemon em silêncio: capture, registre com `self.log.error(msg, traceback)` e siga.
- Commits e PRs sem menção a IA ou assistente (regra do dono do projeto).
