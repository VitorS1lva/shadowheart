<div align="center">

<img src="assets/ninja.png" alt="Shadowheart" width="160">

# Shadowheart

**Aperte um atalho, marque um trecho da tela e receba a questão resolvida por uma IA local com visão.**

![Windows](https://img.shields.io/badge/Windows-10%20%7C%2011-0078D6?style=for-the-badge&logo=windows&logoColor=white)
![Python](https://img.shields.io/badge/Python-3.10%2B-3776AB?style=for-the-badge&logo=python&logoColor=white)
![llama.cpp](https://img.shields.io/badge/llama.cpp-Vulkan-D62856?style=for-the-badge)
![100% local](https://img.shields.io/badge/IA-100%25%20local-2EA043?style=for-the-badge)

[Instalação](#-instalação) •
[Como usar](#-como-usar) •
[Perguntas](#-perguntas-sobre-o-print) •
[Configuração](#%EF%B8%8F-configuração) •
[Arquivos](#-arquivos)

</div>

---

## ✨ O que ele faz

| | |
|---|---|
| 📸 **Captura com atalho** | Um atalho tira o print só do trecho que você escolher, com uma seleção visível ou totalmente invisível |
| 🧠 **Resolve questões** | O print vai para um LLM com visão rodando na sua GPU. Ele resolve passo a passo e termina com `Resposta:` |
| 💬 **Conversa sobre o print** | Pergunte "por que não é a C?" e a IA responde lembrando do print e de tudo o que já foi dito |
| 🥷 **Discreto** | Fica na bandeja do Windows, sem janelas. O servidor de IA sobe e desce junto com ele |
| 📝 **Tudo registrado** | Cada sessão tem um log com respostas, velocidade (tokens/s) e os prints salvos |
| 🌐 **rentry opcional** | Publica cada resposta numa página do rentry.co, para abrir no celular |

## 🚀 Instalação

> [!NOTE]
> Requer Windows 10 ou 11, Python 3.10 ou mais novo e uma GPU com suporte a Vulkan.

1. Instale o Python, se ainda não tiver:
   ```powershell
   winget install Python.Python.3.13
   ```
2. Dê dois cliques em **`Shadowheart.bat`**. Na primeira vez, ele prepara o ambiente sozinho.
3. No menu, escolha **Instalação** e um dos modelos. Ele baixa o llama.cpp e o modelo para `Área de Trabalho\Shadowheart` e configura tudo.
4. Ajuste o resto em **Configurações** (atalhos, rentry, servidor).

> [!TIP]
> Preferências ficam em `config/settings.json`. Senhas (rentry, chave da API) e caminhos do modelo ficam no `.env` da pasta do projeto, que é criado sozinho e **não vai para o git**.

## 🎯 Como usar

Abra o **`Shadowheart.bat`** e escolha o modo:

<table>
<tr>
<th width="50%">👁️ Modo visível</th>
<th width="50%">🥷 Modo incógnito</th>
</tr>
<tr>
<td valign="top">

1. Aperte **`Shift+Del`**.
2. Uma camada escura cobre a tela: arraste para marcar a área.
3. `Esc` ou o botão direito cancela.

</td>
<td valign="top">

1. Ponha o mouse num canto do trecho e dê um **toque no `Shift`** (apertar e soltar rápido, sozinho).
2. Leve o mouse ao canto oposto e toque de novo.
3. Nada aparece na tela. Se o 2º canto não vier em 20 s, a marcação expira.

</td>
</tr>
</table>

A resposta aparece no console e no log da sessão.

> [!NOTE]
> O toque no Shift só conta se ele for solto em até 400 ms, sem outra tecla ou clique no meio. Digitar maiúsculas, usar `Shift+setas` ou `Shift+clique` não tira prints.

### 💬 Perguntas sobre o print

Depois de cada resposta, o rodapé do console mostra **`Pergunte sobre o print N ›`**. Digite e aperte `Enter`: a IA recebe o print e toda a conversa até ali, então dá para encadear perguntas.

- `Esc` limpa a linha. `Esc` duas vezes com a linha vazia encerra a sessão.
- Um print novo substitui a conversa: perguntas sobre o print anterior deixam de ser aceitas.
- Perguntas e respostas também vão para o log.

### 🗂️ Bandeja

O Shadowheart roda em segundo plano, com o ninja na bandeja (na setinha de ícones ocultos):

| Opção | O que faz |
|---|---|
| **Abrir console** | Reabre a janela de logs (ou dê duplo clique no ícone) |
| **Capturar agora** | Mesmo efeito do atalho |
| **Kill** | Encerra o Shadowheart e o servidor de IA |

> [!IMPORTANT]
> Fechar o console no X **não** encerra o programa. Para encerrar, use o **Kill** da bandeja ou:
> ```powershell
> .\Shadowheart.bat --kill
> ```

## 🧠 Servidor de IA

```
Shadowheart.bat ─► console (CMD) ─► daemon (fundo) ─► llama-server (GPU, sem janela)
                       ▲                  │
                       └──── log ◄────────┘
```

O Shadowheart sobe o próprio `llama-server` (build oficial b13132 Vulkan) **sem janela** e o encerra no Kill. Se o Shadowheart morrer de outro jeito, o servidor morre junto e não fica ocupando a VRAM.

O log da sessão registra o início, a configuração, o tempo de carga, a velocidade de cada resposta (tokens/s e aproveitamento do MTP) e as quedas. A saída completa do servidor fica em `logs/<sessão>_llama-server.txt`.

## ⚙️ Configuração

Os dois JSON são relidos a cada print: edite e o próximo print já usa a mudança.

### `config/prompts.json`

Define como a IA responde: `system` (papel e regras), `user` (enviado com cada print) e `followup` (enviado com cada pergunta; `{pergunta}` vira o que você digitou). Por padrão, a IA age como **resolvedora de questões**.

### `config/settings.json`

<details>
<summary><b>Atalhos</b></summary>

| Chave | Descrição |
|---|---|
| `hotkey` | Atalho do modo visível: `"shift+del"`, `"ctrl+alt+s"`, `"f9"`... Precisa reiniciar |
| `hotkey_incognito` | `"shift"` = toque isolado no Shift; também aceita uma combinação |
| `shift_tap_max_ms` | Tempo máximo do toque no Shift (400 ms) |

</details>

<details>
<summary><b>IA (<code>llm</code>)</b></summary>

| Chave | Descrição |
|---|---|
| `base_url` | Qualquer servidor compatível com a API da OpenAI (llama.cpp, LM Studio...) |
| `model` | `"auto"` escolhe o primeiro modelo cujo nome contém `model_match` |
| `temperature`, `max_tokens` | Parâmetros da resposta |
| `disable_thinking` | Pede ao Qwen para responder sem a etapa de raciocínio (mais rápido) |

</details>

<details>
<summary><b>Captura (<code>capture</code>)</b></summary>

| Chave | Descrição |
|---|---|
| `incognito_region` | `"corners"` (padrão, 2 cantos), `"monitor"`, `"all"`, `"last"` ou `[x, y, largura, altura]` |
| `corner_timeout_seconds` | Tempo para marcar o 2º canto (20 s) |
| `max_image_side` | Lado máximo da imagem enviada à IA |
| `save_captures` | Salva os prints em `captures/` |

</details>

<details>
<summary><b>Servidor (<code>server</code>)</b></summary>

| Chave | Descrição |
|---|---|
| `autostart` | Sobe o servidor próprio. Ligado, o endereço da IA é sempre `http://host:port/v1` |
| `model`, `mmproj` | O modelo GGUF e o arquivo de visão |
| `context`, `gpu_layers` | Tamanho do contexto e camadas na GPU |
| `kv_cache_type`, `mtp` | Compressão do cache e decodificação MTP |
| `extra_args` | Qualquer opção extra do `llama-server` |

</details>

## 📁 Arquivos

| Caminho | Conteúdo |
|---|---|
| `config/prompts.json` | Prompts da IA |
| `config/settings.json` | Atalhos, IA, captura, servidor e rentry |
| `.env` | Senhas e caminhos deste PC (local, fora do git) |
| `logs/Sessao_DD_MM_YYYY_HH_MM_Log_de_execucao.txt` | Log de cada sessão |
| `captures/<sessão>/print_NNN.png` | Prints da sessão |

## 📌 Observações

- Enquanto o Shadowheart roda, **`Shift+Del` fica reservado para ele**: no Explorer, o atalho deixa de apagar arquivos direto.
- Para reinstalar as dependências, rode `setup.bat`.

<div align="center">
<br>
<img src="assets/ninja.png" alt="" width="40">
<br>
<sub>Feito para rodar na sua máquina, sem nuvem.</sub>
</div>
