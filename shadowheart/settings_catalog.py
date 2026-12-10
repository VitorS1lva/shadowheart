"""Parametros editaveis pelo menu Configuracoes do console: rotulo, descricao e tipo de cada um."""
from dataclasses import dataclass


@dataclass(frozen=True)
class Param:
    path: tuple[str, ...]
    label: str
    desc: str
    kind: str  # "str", "int", "float", "bool", "choice", "list"
    choices: tuple[str, ...] = ()
    restart: bool = False  # so vale depois de reiniciar a sessao


SECTIONS: list[tuple[str, list[Param]]] = [
    ("Atalhos", [
        Param(("hotkey",), "Atalho do modo Visível", "Combinação de teclas, ex.: shift+del, ctrl+alt+p, f9.", "str", restart=True),
        Param(("hotkey_incognito",), "Atalho do modo Incógnito", "\"shift\" = toque isolado no Shift; ou uma combinação como ctrl+f9.", "str", restart=True),
        Param(("shift_tap_max_ms",), "Toque no Shift (ms)", "Tempo máximo segurando o Shift para contar como toque.", "int", restart=True),
    ]),
    ("Captura", [
        Param(("capture", "incognito_region"), "Região no Incógnito", "corners = 2 toques marcam os cantos; monitor = monitor do mouse; all = todos; last = última área.", "choice", ("corners", "monitor", "all", "last")),
        Param(("capture", "corner_timeout_seconds"), "Tempo entre os cantos (s)", "Depois disso, o 1º canto expira.", "int"),
        Param(("capture", "max_image_side"), "Tamanho máximo do print (px)", "Lado maior enviado à IA. Menor = mais rápido, maior = lê melhor textos pequenos.", "int"),
        Param(("capture", "save_captures"), "Salvar prints em captures/", "Guarda cada print em PNG na pasta da sessão.", "bool"),
    ]),
    ("IA", [
        Param(("llm", "temperature"), "Temperatura", "0 a 1. Mais baixo = respostas mais exatas e repetíveis.", "float"),
        Param(("llm", "max_tokens"), "Tamanho máximo da resposta (tokens)", "Aumente se as respostas vierem cortadas.", "int"),
        Param(("llm", "timeout_seconds"), "Tempo limite da resposta (s)", "Desiste da resposta depois disso.", "int"),
        Param(("llm", "disable_thinking"), "Desligar o raciocínio interno", "Ligado = responde mais rápido, sem a etapa de \"pensar\".", "bool"),
        Param(("llm", "base_url"), "Endereço da IA", "Usado só com o servidor automático desligado.", "str"),
        Param(("llm", "api_key"), "Chave da API", "Só para servidores que exigem chave.", "str"),
    ]),
    ("Rentry", [
        Param(("rentry", "enabled"), "Publicar no rentry.co", "Cada resposta substitui o conteúdo da página.", "bool"),
        Param(("rentry", "slug"), "Página (slug)", "Final do endereço: rentry.co/<slug>.", "str"),
        Param(("rentry", "edit_code"), "Senha da página (edit code)", "A senha definida ao criar a página.", "str"),
        Param(("rentry", "captcha_code"), "Código do captcha", "Só é usado se o rentry bloquear a página por senhas erradas.", "str"),
        Param(("rentry", "header_image"), "Imagem do topo da página", "Endereço de uma imagem (banner); vazio = sem imagem.", "str"),
        Param(("rentry", "timeout_seconds"), "Tempo limite (s)", "Desiste da publicação depois disso.", "int"),
    ]),
    ("Servidor local", [
        Param(("server", "autostart"), "Iniciar o llama-server junto", "Desligado = use um servidor seu em \"Endereço da IA\".", "bool", restart=True),
        Param(("server", "exe"), "Arquivo do llama-server.exe", "Caminho do servidor do llama.cpp neste PC.", "str", restart=True),
        Param(("server", "model"), "Arquivo do modelo (.gguf)", "Caminho completo do modelo.", "str", restart=True),
        Param(("server", "mmproj"), "Arquivo de visão (mmproj)", "Caminho do mmproj; vazio desliga a visão.", "str", restart=True),
        Param(("server", "gpu_layers"), "Camadas na GPU", "999 = tudo na GPU. Diminua se faltar VRAM.", "int", restart=True),
        Param(("server", "context"), "Contexto (tokens)", "Memória da conversa. Maior usa mais VRAM.", "int", restart=True),
        Param(("server", "kv_cache_type"), "Cache KV", "q8_0 economiza VRAM; f16 é o padrão do llama.cpp.", "choice", ("q8_0", "q4_0", "f16"), restart=True),
        Param(("server", "mtp"), "MTP (geração antecipada)", "Só ligue com modelos que trazem MTP.", "bool", restart=True),
        Param(("server", "port"), "Porta", "Porta local do llama-server.", "int", restart=True),
        Param(("server", "ready_timeout_seconds"), "Tempo para carregar (s)", "Quanto esperar o modelo carregar.", "int", restart=True),
        Param(("server", "extra_args"), "Argumentos extras", "Flags extras do llama-server, separadas por espaço.", "list", restart=True),
    ]),
]


def fmt(p: Param, value) -> str:
    if p.kind == "bool":
        return "ligado" if value else "desligado"
    if p.kind == "list":
        return " ".join(map(str, value or [])) or "(vazio)"
    return "(vazio)" if value in ("", None) else str(value)


def parse(p: Param, text: str):
    """Converte o texto digitado. Levanta ValueError com uma mensagem para o usuario."""
    t = text.strip()
    if p.kind == "int":
        try:
            return int(t)
        except ValueError:
            raise ValueError("digite um número inteiro") from None
    if p.kind == "float":
        try:
            return float(t.replace(",", "."))
        except ValueError:
            raise ValueError("digite um número, ex.: 0.2") from None
    if p.kind == "list":
        return t.split()
    if p.kind == "choice" and t not in p.choices:
        raise ValueError("use uma destas opções: " + ", ".join(p.choices))
    if p.path[-1].startswith("hotkey") and not (p.path[-1] == "hotkey_incognito" and t.lower() == "shift"):
        from .win import parse_hotkey
        parse_hotkey(t)  # ValueError com a tecla desconhecida
    return t
