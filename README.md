# Shadowheart

Tira um print da tela com um atalho e manda para a LLM local, que responde conforme o prompt do `config/prompts.json`.

## Primeira vez

1. Tenha o Python 3.10 ou mais novo instalado (`winget install Python.Python.3.13`).
2. Dê dois cliques em **`Shadowheart.bat`**: na primeira vez ele prepara o ambiente sozinho.
3. No menu, escolha **Instalação** e um dos modelos. Ele baixa o llama.cpp e o modelo para `Área de Trabalho\Shadowheart` e configura tudo.
4. Ajuste o resto em **Configurações** (atalhos, rentry, servidor). As preferências ficam em `config/settings.json`; senhas (rentry, chave da API) e caminhos do modelo ficam no `.env` da pasta do projeto, que é criado sozinho e não vai para o git.

## Como usar

1. Dê dois cliques em **`Shadowheart.bat`**.
2. Escolha o modo:
   - **[1] Visível**: ao apertar o atalho, aparece uma camada escura. Arraste para escolher a área. `Esc` ou botão direito cancela.
   - **[2] Incógnito**: nada aparece na tela. Ponha o mouse num canto do trecho e dê um **toque no Shift** (apertar e soltar rápido, sozinho); leve o mouse ao canto oposto e toque de novo. O print é desse retângulo. Se o 2º canto não vier em `capture.corner_timeout_seconds` (20 s), a marcação expira.
3. No modo visível, aperte **Shift+Del** para tirar o print. A resposta da IA aparece no console e no log da sessão.

### Perguntas sobre o print

Depois de cada resposta, o rodapé do console mostra **"Pergunte sobre o print N ›"**. Digite e aperte Enter: a IA recebe o print e toda a conversa até ali, então dá para encadear perguntas ("por que não é 6?", "e o que significa o +?"). `Esc` limpa a linha.

Quando um print novo é tirado, a conversa passa a ser sobre ele; perguntas sobre o print anterior deixam de ser aceitas. As perguntas e respostas também vão para o log da sessão. O texto que acompanha cada pergunta fica em `followup` no `prompts.json` (`{pergunta}` é trocado pelo que você digitou).

O toque no Shift só conta quando o Shift é solto em até `shift_tap_max_ms` (400 ms) sem nenhuma outra tecla ou clique no meio. Por isso digitar maiúsculas, usar Shift+setas ou Shift+clique não dispara prints.

O programa fica rodando em segundo plano, com o ícone do ninja na bandeja (na setinha de ícones ocultos):

| Opção | O que faz |
|---|---|
| Abrir console | Reabre a janela de logs (também abre com duplo clique no ícone) |
| Capturar agora | Mesmo efeito do atalho |
| **Kill** | Encerra o Shadowheart |

Fechar o console no X **não** encerra o programa; só o **Kill** da bandeja encerra (ou `Shadowheart.bat --kill`).

## Servidor de IA

O Shadowheart inicia o próprio servidor de IA (`server/llama.cpp/llama-server.exe`, build oficial b13132 Vulkan) junto com a sessão, **sem janela**, e o encerra no Kill. Se o Shadowheart morrer de outro jeito, o servidor morre junto e não fica ocupando a VRAM.

Tudo vai para o log da sessão: início, configuração, tempo até ficar pronto, velocidade de cada resposta (tokens/s e aproveitamento do MTP), quedas inesperadas e encerramento. A saída completa do servidor fica em `logs/<sessão>_llama-server.txt`.

## Arquivos

| Caminho | Conteúdo |
|---|---|
| `config/prompts.json` | Prompt do sistema (`system`) e a instrução enviada com cada print (`user`) |
| `config/settings.json` | Atalho, endereço do servidor de IA, região do modo incógnito, etc. |
| `logs/Sessao_DD_MM_YYYY_HH_MM_Log_de_execucao.txt` | Log de cada sessão |
| `captures/<sessão>/print_NNN.png` | Prints da sessão (desligue com `capture.save_captures: false`) |

Os dois JSON são relidos a cada print: edite e o próximo print já usa a mudança.

### settings.json

- `hotkey`: atalho do modo visível, por exemplo `"shift+del"`, `"ctrl+alt+s"` ou `"f9"`. Precisa de reinício.
- `hotkey_incognito`: atalho do modo incógnito. `"shift"` = toque isolado no Shift; também aceita uma combinação como as do `hotkey`.
- `llm.base_url`: qualquer servidor compatível com a API da OpenAI (Bionic/LM Studio, llama.cpp `llama-server`...).
- `llm.model`: `"auto"` escolhe o primeiro modelo do servidor cujo nome contém `llm.model_match`.
- `llm.disable_thinking`: pede ao Qwen para responder sem a etapa de raciocínio (mais rápido).
- `capture.incognito_region`: `"corners"` (padrão: seleção invisível pelos 2 cantos), `"monitor"` (monitor onde está o mouse), `"all"` (todos), `"last"` (última área escolhida no modo visível) ou `[x, y, largura, altura]`.
- `server.autostart`: liga o servidor de IA próprio. Com ele ligado, o endereço da IA é sempre `http://host:port/v1` do bloco `server`.
- `server.model` / `server.mmproj`: o modelo GGUF e o arquivo de visão.
- `server.context`, `server.gpu_layers`, `server.kv_cache_type`, `server.mtp`: ajustes de carga (contexto, camadas na GPU, compressão do cache, decodificação MTP). `server.extra_args` recebe qualquer opção extra do `llama-server`.

## Observações

- Enquanto o Shadowheart roda, **Shift+Del fica reservado para ele**. No Explorer, esse atalho deixa de apagar arquivos direto.
- Para reinstalar as dependências: `setup.bat`.
