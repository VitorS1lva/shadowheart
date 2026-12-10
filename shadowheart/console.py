"""Console do Shadowheart.

Sem --attach: desenha o cabecalho, pergunta o modo (Visivel/Incognito), inicia o daemon
em segundo plano e passa a mostrar os logs.
Com --attach: so se conecta a sessao que ja esta rodando (usado pela bandeja).

Fechar esta janela no X encerra apenas o console. O daemon segue rodando ate o Kill da bandeja.
"""
import argparse
import json
import msvcrt
import os
import re
import shutil
import subprocess
import sys
import textwrap
import time
from multiprocessing.connection import AuthenticationError, Client
from pathlib import Path

from . import APP_NAME, win
from .logger import new_log_path
from .paths import ICON_ICO, ICON_PNG, ROOT, STATE_FILE, VENV_PYTHONW

ESC = "\x1b["
RESET = ESC + "0m"
LOG_RE = re.compile(r"^\[(Info|Warning|Error)\] (\[\d\d:\d\d:\d\d\]) (.*)$")
BOLD_RE = re.compile(r"\*\*(.+?)\*\*")
TAKEN_RE = re.compile(r"^\[Info\] \[[\d:]+\] O print (\d+) foi tirado")
ANSWER_RE = re.compile(r"^\[Info\] \[[\d:]+\] Resposta do print (\d+) ")
FAILED_RE = re.compile(r"^\[Error\] \[[\d:]+\] (?:A IA não respondeu ao print|O print"
                       r"|Erro inesperado ao processar o print) (\d+)\b")
LEVEL_COLOR = {"Info": "38;5;81", "Warning": "38;5;220", "Error": "38;5;203"}
MODE_TEXT = {"visible": ("VISÍVEL", "38;5;84"), "incognito": ("INCÓGNITO", "38;5;177")}

KILL_EVENT_NAME = "Local\\ShadowheartKill"
ESC_CONFIRM_SECONDS = 2.0  # janela para o segundo Esc (troca de modo)

DETACHED_PROCESS = 0x00000008
CREATE_NEW_PROCESS_GROUP = 0x00000200
CREATE_BREAKAWAY_FROM_JOB = 0x01000000

NINJA = [s.center(17) for s in (
    "▄▄█████▄▄",
    "▄█████████▄",
    "████▀▀▀▀▀████",
    "███▄▄   ▄▄███",
    "▀███▄▄▄███▀",
    "▄█▀▀███████▀▀█▄",
)]

FONT = {
    "S": ["███████╗", "██╔════╝", "███████╗", "╚════██║", "███████║", "╚══════╝"],
    "H": ["██╗  ██╗", "██║  ██║", "███████║", "██╔══██║", "██║  ██║", "╚═╝  ╚═╝"],
    "A": [" █████╗ ", "██╔══██╗", "███████║", "██╔══██║", "██║  ██║", "╚═╝  ╚═╝"],
    "D": ["██████╗ ", "██╔══██╗", "██║  ██║", "██║  ██║", "██████╔╝", "╚═════╝ "],
    "O": [" ██████╗ ", "██╔═══██╗", "██║   ██║", "██║   ██║", "╚██████╔╝", " ╚═════╝ "],
    "W": ["██╗    ██╗", "██║    ██║", "██║ █╗ ██║", "██║███╗██║", "╚███╔███╔╝", " ╚══╝╚══╝ "],
    "E": ["███████╗", "██╔════╝", "█████╗  ", "██╔══╝  ", "███████╗", "╚══════╝"],
    "R": ["██████╗ ", "██╔══██╗", "██████╔╝", "██╔══██╗", "██║  ██║", "╚═╝  ╚═╝"],
    "T": ["████████╗", "╚══██╔══╝", "   ██║   ", "   ██║   ", "   ██║   ", "   ╚═╝   "],
}
NINJA_ROWS = 12  # linhas de texto do ninja no cabecalho (cada linha = 2 pixels na vertical)


def ninja_art(rows: int = NINJA_ROWS) -> tuple[list[str], int]:
    """Desenha o icone do ninja (assets/ninja_white.png) com meio-blocos e cores de 24 bits:
    cada caractere mostra 2 pixels quadrados (em cima e embaixo), com tons de cinza nas bordas.
    Devolve (linhas com ANSI, largura visivel). Sem a imagem, usa o desenho simples em texto."""
    try:
        from PIL import Image
        img = Image.open(ICON_PNG).convert("RGBA")
        img = img.crop(img.getbbox() or (0, 0, *img.size))
        h = rows * 2
        w = max(1, round(img.width * h / img.height))
        alpha = img.getchannel("A").resize((w, h), Image.LANCZOS)
    except (OSError, ValueError):
        return [ln.center(17) for ln in NINJA], 17
    px = alpha.load()

    def shade(a: int) -> str:
        v = 70 + a * 185 // 255  # borda cinza, miolo branco
        return f"{v};{v};{v}"

    lines = []
    for y in range(0, h, 2):
        out_ln = []
        for x in range(w):
            top, bot = px[x, y], px[x, y + 1]
            if top < 40 and bot < 40:
                out_ln.append(" ")
            elif bot < 40:
                out_ln.append(f"{ESC}38;2;{shade(top)}m▀{RESET}")
            elif top < 40:
                out_ln.append(f"{ESC}38;2;{shade(bot)}m▄{RESET}")
            else:
                out_ln.append(f"{ESC}38;2;{shade(top)};48;2;{shade(bot)}m▀{RESET}")
        lines.append("".join(out_ln))
    return lines, w


TITLE_ROWS = ["".join(FONT[ch][i] for ch in "SHADOWHEART") for i in range(6)]
TITLE_COLORS = ["38;5;203", "38;5;197", "38;5;161", "38;5;125", "38;5;89", "38;5;53"]


NINJA_ART = ninja_art()


def c(code: str, text: str) -> str:
    return f"{ESC}{code}m{text}{RESET}"


def out(text: str) -> None:
    sys.stdout.write(text)
    sys.stdout.flush()


class Screen:
    """Cabecalho fixo no topo; os logs rolam embaixo (scroll region ANSI)."""

    def __init__(self, state: dict | None):
        self.state = state
        self.lines: list[str] = []
        self.in_code = False
        self.first = True
        self.size = (0, 0)
        self.input_enabled = False
        self.buffer = ""
        self.cur_print = 0   # ultimo print tirado (visto no log)
        self.answered = 0    # ultimo print que ja recebeu resposta
        self.esc_at = 0.0    # quando o Esc foi apertado com a linha vazia (confirmacao da troca de modo)
        self.failed = 0      # ultimo print que ficou sem resposta (erro)

    # ----- cabecalho -----
    def header(self, cols: int) -> list[str]:
        rule = c("38;5;238", "━" * cols)
        rows = [rule]
        art, art_w = NINJA_ART
        big_width = art_w + 4 + len(TITLE_ROWS[0])
        if cols >= big_width + 2:
            pad = " " * ((cols - big_width) // 2)
            first = (len(art) - len(TITLE_ROWS)) // 2  # titulo centralizado na altura do ninja
            for i, ln in enumerate(art):
                t = i - first
                title = c(TITLE_COLORS[t], TITLE_ROWS[t]) if 0 <= t < len(TITLE_ROWS) else ""
                rows.append(pad + ln + "    " + title)
        else:
            title = f"◆  {APP_NAME.upper()}  ◆"
            rows.append(" " * max(0, (cols - len(title)) // 2) + c("1;38;5;197", title))
        rows.append(self._info_line())
        rows.append(" " + c("38;5;244", "Fechar esta janela não encerra o Shadowheart • "
                                        "Para encerrar: ícone do ninja na bandeja → Kill"))
        rows.append(rule)
        return rows

    def _info_line(self) -> str:
        if not self.state:
            return " " + c("38;5;244", "Sessão ainda não iniciada")
        label, color = MODE_TEXT.get(self.state["mode"], (self.state["mode"], "97"))
        sep = c("38;5;238", "  │  ")
        return (" " + c("38;5;244", "Modo ") + c("1;" + color, label) + sep
                + c("38;5;244", "Atalho ") + c("97", self.state.get("hotkey", "").upper()) + sep
                + c("38;5;244", "Sessão ") + c("97", self.state.get("session", "")) + sep
                + c("38;5;244", "PID ") + c("97", str(self.state.get("pid", ""))))

    # ----- desenho -----
    def redraw(self) -> None:
        cols, rows = shutil.get_terminal_size((120, 30))
        self.size = (cols, rows)
        head = self.header(cols)
        self.top = len(head) + 1
        bottom = rows - 1 if self.input_enabled else rows  # ultima linha fica para a pergunta
        out(f"{ESC}?25l{ESC}r{ESC}2J{ESC}H" + "\n".join(head))
        if bottom > self.top:
            out(f"{ESC}{self.top};{bottom}r{ESC}{self.top};1H")
        out("\x1b7")  # guarda a posicao dos logs
        self.in_code = False
        self.first = True  # primeira linha sai colada no cabecalho, sem pular linha
        visible = max(1, bottom - self.top + 1)
        for line in self.lines[-visible:]:
            self._print(line)
        self.draw_input()

    def check_resize(self) -> None:
        if shutil.get_terminal_size((120, 30)) != self.size:
            self.redraw()

    def add(self, line: str) -> None:
        self.lines.append(line)
        if len(self.lines) > 5000:
            del self.lines[:1000]
        if m := TAKEN_RE.search(line):
            self.cur_print = int(m.group(1))
        elif m := ANSWER_RE.search(line):
            self.answered = int(m.group(1))
        elif (m := FAILED_RE.search(line)) and int(m.group(1)) != self.answered:
            self.failed = int(m.group(1))
        self._print(line)
        self.draw_input()

    # ----- linha de pergunta (rodape) -----
    def can_ask(self) -> bool:
        return self.cur_print > 0 and self.answered == self.cur_print

    def draw_input(self) -> None:
        if not self.input_enabled:
            return
        cols, rows = self.size
        if self.cur_print == 0:
            prompt, color = "Tire um print para poder perguntar sobre ele", "38;5;244"
        elif self.failed == self.cur_print and not self.can_ask():
            prompt, color = f"O print {self.cur_print} ficou sem resposta; tire outro print", "38;5;203"
        elif not self.can_ask():
            prompt, color = f"Aguardando a resposta do print {self.cur_print}...", "38;5;220"
        else:
            prompt, color = f"Pergunte sobre o print {self.cur_print} ›", "1;38;5;197"
        room = max(10, cols - len(prompt) - 3)
        shown = self.buffer[-room:]
        out(f"{ESC}{rows};1H{ESC}2K " + c(color, prompt) + " " + shown + f"{ESC}?25h")

    def note(self, text: str) -> None:
        """Aviso so deste console (nao vai para o log da sessao)."""
        self._emit(c("38;5;244", "  " + text))
        self.draw_input()

    def _print(self, line: str) -> None:
        m = LOG_RE.match(line)
        if m:
            level, stamp, msg = m.groups()
            text = c("1;" + LEVEL_COLOR[level], f"[{level}]") + " " + c("38;5;244", stamp) + " " + msg
        else:
            if line.strip().startswith("```"):
                self.in_code = not self.in_code
                text = c("38;5;240", line)
            elif self.in_code:
                text = c("38;5;150", line)
            else:  # **negrito** do Markdown vira negrito de verdade
                text = c("97", BOLD_RE.sub(lambda m: f"{ESC}1;38;5;222m{m.group(1)}{ESC}22;97m", line))
        self._emit(text)

    def _emit(self, text: str) -> None:
        if self.input_enabled:  # volta para a area dos logs, escreve e guarda a posicao de novo
            out(f"{ESC}?25l\x1b8" + ("" if self.first else "\n") + text + "\x1b7")
            self.first = False
        else:
            self.message(text)

    def message(self, text: str) -> None:
        out(("" if self.first else "\n") + text)
        self.first = False

    def restore(self) -> None:
        out(f"{ESC}r{ESC}?25h{RESET}\n")


# ---------- sessao ----------
def read_state() -> dict | None:
    try:
        state = json.loads(STATE_FILE.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    # daemon.json copiado de outro PC pode ter um PID que aqui e de outro programa: confere o log tambem
    if not Path(str(state.get("log", ""))).exists():
        return None
    return state if win.process_alive(int(state.get("pid", 0))) else None


def missing_model() -> str | None:
    """Caminho do modelo configurado, se ele nao existir neste PC (pasta copiada de outro PC)."""
    from .config import load_settings
    from .paths import resolve_path
    srv = load_settings().get("server", {})
    if not srv.get("autostart"):
        return None
    if not srv.get("model"):
        return "model: (nenhum modelo configurado)"
    for key in ("exe", "model", "mmproj"):
        if srv.get(key) and not resolve_path(srv[key]).exists():
            return f"{key}: {srv[key]}"
    return None


def check_model(screen: Screen) -> str:
    """Devolve 'ok', 'install' ou 'back'."""
    missing = missing_model()
    if not missing:
        return "ok"
    choice = menu(screen, "O modelo de IA configurado não existe neste PC:", [
        ("Ir para a Instalação", f"Baixa um modelo e corrige o settings.json. Faltando → {missing}", "38;5;81"),
        ("Iniciar mesmo assim", "Os prints serão tirados, mas ficarão sem resposta.", "38;5;220"),
        ("Voltar", "Volta ao menu principal.", "38;5;244"),
    ])
    return {0: "install", 1: "ok"}.get(choice, "back")


def refresh_launcher() -> None:
    """Mantem o atalho da pasta da area de trabalho apontando para esta copia do Shadowheart."""
    try:
        from . import installer
        if installer.install_dir().exists():
            installer.write_launcher(installer.install_dir())
    except OSError:
        pass


MenuItem = tuple[str, str, str]  # (titulo, descricao, cor do titulo)


def read_menu_key() -> str:
    """Devolve 'up', 'down', 'enter', 'back' ou o caractere digitado."""
    ch = msvcrt.getwch()
    if ch in ("\x00", "\xe0"):
        return {"H": "up", "P": "down"}.get(msvcrt.getwch(), "")
    if ch == "\r":
        return "enter"
    if ch in ("\x1b", "\x08"):
        return "back"
    if ch == "\x03":
        raise KeyboardInterrupt
    return ch.lower()


def menu(screen: Screen, title: str, items: list[MenuItem], hint: str = "") -> int | None:
    """Menu com setas (ou o numero da opcao). Devolve o indice escolhido ou None (Esc)."""
    sel = 0
    while True:
        cols = shutil.get_terminal_size((120, 30)).columns
        screen.lines.clear()
        screen.redraw()
        screen.message(c("1;97", f"  {title}"))
        screen.message("")
        for i, (name, desc, color) in enumerate(items):
            active = i == sel
            mark = c("1;38;5;197", " ❯ ") if active else "   "
            label = c(("1;7;" if active else "1;") + color, f" {i + 1}. {name} ")
            screen.message(f" {mark}{label}")
            if len(items) > 4 and not active:  # lista longa: so a opcao marcada mostra a descricao
                continue
            for para in desc.split("\n"):
                key, sep, rest = para.partition(": ")
                if sep and len(key) <= 12:  # "Rotulo: texto" -> rotulo destacado e texto recuado
                    lines = textwrap.wrap(rest, max(20, cols - 24))
                    for j, ln in enumerate(lines):
                        tag = c("1;38;5;81", f"{key:<11}") if j == 0 else " " * 11
                        screen.message("        " + tag + " " + c("38;5;252" if active else "38;5;242", ln))
                    continue
                for ln in textwrap.wrap(para, max(20, cols - 10)):
                    screen.message("        " + c("38;5;252" if active else "38;5;242", ln))
        screen.message("")
        screen.message(c("38;5;244", "  ↑/↓ escolhe  •  Enter confirma  •  Esc volta" + (f"  •  {hint}" if hint else "")))
        key = read_menu_key()
        if key == "up":
            sel = (sel - 1) % len(items)
        elif key == "down":
            sel = (sel + 1) % len(items)
        elif key == "enter":
            return sel
        elif key == "back":
            return None
        elif key.isdigit() and 1 <= int(key) <= len(items):
            return int(key) - 1


def ask_mode(screen: Screen) -> str | None:
    choice = menu(screen, "Escolha o modo desta sessão:", [
        ("Visível", "Mostra uma caixa de seleção para você escolher a área com o mouse.", "38;5;84"),
        ("Incógnito", "Não mostra nada na tela: marque os 2 cantos da área tocando no Shift.", "38;5;177"),
    ])
    return None if choice is None else ("visible", "incognito")[choice]


def main_menu(screen: Screen) -> str | None:
    choice = menu(screen, "O que você quer fazer?", [
        ("Selecionar modo", "Inicia o Shadowheart em modo Visível ou Incógnito.", "38;5;84"),
        ("Instalação", "Baixa o llama.cpp e um modelo de IA para uma pasta na área de trabalho "
                       "e deixa tudo configurado.", "38;5;81"),
        ("Configurações", "Ajusta atalhos, captura, IA, rentry e o servidor local.", "38;5;222"),
        ("Sair", "Fecha esta janela.", "38;5;244"),
    ])
    return {0: "mode", 1: "install", 2: "settings"}.get(choice)


def settings_flow(screen: Screen) -> None:
    """Lista os parametros com o valor atual; Enter pede o valor novo e grava no settings.json."""
    from . import settings_catalog as cat
    from .config import ENV_BY_PATH, get_setting, load_settings, save_setting
    rows: list = []  # str = titulo de secao, Param = linha selecionavel
    for section, params in cat.SECTIONS:
        rows.append(section)
        rows.extend(params)
    selectable = [i for i, r in enumerate(rows) if not isinstance(r, str)]
    pos, status = 0, ""
    while True:
        settings = load_settings()
        cols, term_rows = shutil.get_terminal_size((120, 30))
        screen.lines.clear()
        screen.redraw()
        screen.message(c("1;97", "  Configurações") + c("38;5;244", "  (valem no próximo print; ⟳ = reinicie a sessão; 🔒 = salvo no .env, só neste PC)"))
        sel = selectable[pos]
        room = max(5, term_rows - screen.top - 6)
        first = min(max(0, sel - room // 2), max(0, len(rows) - room))
        width = min(44, max(20, cols // 2 - 4))
        for i in range(first, min(len(rows), first + room)):
            r = rows[i]
            if isinstance(r, str):
                screen.message(c("1;38;5;81", f"  ── {r} "))
                continue
            active = i == sel
            value = cat.fmt(r, get_setting(settings, r.path))
            label = (r.label + (" ⟳" if r.restart else "") + (" 🔒" if r.path in ENV_BY_PATH else "")).ljust(width)[:width]
            vmax = max(8, cols - width - 10)
            value = value if len(value) <= vmax else "…" + value[-(vmax - 1):]
            mark = c("1;38;5;197", " ❯ ") if active else "   "
            screen.message(f" {mark}" + c("1;7;97" if active else "97", f" {label}") + " " + c("38;5;222", value))
        screen.message("")
        screen.message("  " + c("38;5;250", rows[sel].desc))
        screen.message(c("38;5;244", "  ↑/↓ escolhe  •  Enter altera  •  Esc volta") + (f"   {status}" if status else ""))
        key = read_menu_key()
        status = ""
        if key == "up":
            pos = (pos - 1) % len(selectable)
        elif key == "down":
            pos = (pos + 1) % len(selectable)
        elif key == "back":
            return
        elif key == "enter":
            p = rows[sel]
            current = get_setting(settings, p.path)
            new = ask_value(screen, p, current, cat)
            if new is _CANCEL:
                continue
            try:
                save_setting(p.path, new)
            except OSError as exc:
                status = c("38;5;203", f"Não foi possível salvar: {exc}")
            else:
                status = c("38;5;84", f"✔ {p.label} = {cat.fmt(p, new)}")


_CANCEL = object()


def ask_value(screen: Screen, p, current, cat):
    """Pede o valor novo: menu para ligado/desligado e opcoes; linha de texto para o resto."""
    if p.kind in ("bool", "choice"):
        options = [True, False] if p.kind == "bool" else list(p.choices)
        items = [(cat.fmt(p, o) + ("  (atual)" if o == current else ""), "", "38;5;222") for o in options]
        choice = menu(screen, f"{p.label} — atual: {cat.fmt(p, current)}", items)
        return _CANCEL if choice is None else options[choice]
    text = cat.fmt(p, current) if current not in ("", None, []) else ""
    error = ""
    while True:
        screen.lines.clear()
        screen.redraw()
        screen.message(c("1;97", f"  {p.label}"))
        screen.message("  " + c("38;5;250", p.desc))
        screen.message("")
        screen.message("    " + c("38;5;244", "Valor atual  ") + c("38;5;222", cat.fmt(p, current)))
        if error:
            screen.message("    " + c("38;5;203", error))
        screen.message("")
        screen.message(c("38;5;244", "  Enter grava  •  Esc cancela"))
        screen.message("    " + c("1;38;5;197", "Novo valor › ") + text)
        out(f"{ESC}?25h")
        while True:
            ch = msvcrt.getwch()
            if ch in ("\x00", "\xe0"):
                msvcrt.getwch()
            elif ch == "\x1b":
                return _CANCEL
            elif ch == "\x03":
                raise KeyboardInterrupt
            elif ch == "\r":
                break
            elif ch == "\x08":
                if text:
                    text = text[:-1]
                    out("\b \b")
            elif ch >= " ":
                text += ch
                out(ch)
        try:
            return cat.parse(p, text)
        except ValueError as exc:
            error = f"Valor inválido: {exc}"


def _fmt_gb(n: float) -> str:
    return f"{n / 1e9:.1f} GB" if n >= 1e8 else f"{n / 1e6:.0f} MB"


def install_flow(screen: Screen) -> None:
    from . import installer  # so carrega quando a instalacao e aberta
    base = installer.install_dir()
    while True:
        items = []
        for opt in installer.MODELS:
            done = installer.model_paths(opt, base)[0].exists()
            items.append((opt.title + ("  ✔ baixado" if done else ""),
                          f"Serve para: {opt.uses}\nRequer: {opt.hardware}\nDownload: ~{opt.size_gb:.1f} GB",
                          "38;5;177" if opt.abliterated else "38;5;84"))
        choice = menu(screen, "Instalação — escolha o modelo de IA:", items)
        if choice is None:
            return
        opt = installer.MODELS[choice]
        if confirm_install(screen, opt, base, installer.free_gb(base)):
            run_install(screen, installer, opt, base)
            return


def confirm_install(screen: Screen, opt, base: Path, free: float) -> bool:
    screen.lines.clear()
    screen.redraw()
    screen.message(c("1;97", f"  Instalar: {opt.title}"))
    screen.message("")
    rows = [("Pasta", str(base)), ("Modelo", f"{opt.repo} / {opt.file}"),
            ("Download", f"~{opt.size_gb + 0.04:.1f} GB (modelo + visão + llama.cpp)"),
            ("Espaço livre", f"{free:.1f} GB"), ("Requer", opt.hardware)]
    for k, v in rows:
        screen.message("    " + c("38;5;244", f"{k:<13}") + c("97", v))
    screen.message("")
    if free < opt.size_gb + 1:
        screen.message(c("1;38;5;203", "  Espaço insuficiente no disco. Libere espaço e tente de novo."))
        screen.message(c("38;5;244", "  Pressione qualquer tecla para voltar."))
        msvcrt.getwch()
        return False
    screen.message(c("38;5;250", "  O download pode ser pausado: se fechar a janela, ele continua de onde parou."))
    screen.message(c("1;38;5;197", "  Enter") + c("38;5;250", " instala  •  ") + c("1;97", "Esc") + c("38;5;250", " volta"))
    while (key := read_menu_key()) not in ("enter", "back"):
        pass
    return key == "enter"


def run_install(screen: Screen, installer, opt, base: Path) -> None:
    screen.lines.clear()
    screen.redraw()
    screen.message(c("1;97", f"  Instalando {opt.title}"))
    last = {"label": None, "t": 0.0}
    out(f"{ESC}?25l")

    def bar(pct: float, width: int, color: str) -> str:
        fill = int(width * max(0.0, min(1.0, pct)))
        return c(color, "█" * fill) + c("38;5;238", "░" * (width - fill))

    def progress(label: str, done: int, total: int, speed: float, overall) -> None:
        now = time.monotonic()
        new = label != last["label"]
        if not new and now - last["t"] < 0.2 and done != total:
            return
        last["t"] = now
        cols = shutil.get_terminal_size((120, 30)).columns
        width = max(10, min(40, cols - 62))
        # linha do arquivo atual
        if total:
            info = f" {done / total * 100:5.1f}%  {_fmt_gb(done)}/{_fmt_gb(total)}"
            if speed:
                info += f"  {speed / 1e6:.1f} MB/s"
            name = label if len(label) <= 34 else label[:33] + "…"
            file_line = f"  {c('97', name.ljust(34))} {bar(done / total, width, '38;5;81')}{c('38;5;250', info)}"
        else:
            file_line = "  " + c("97", label + "...")
        # linha geral: bytes de todos os downloads + etapa
        pct = overall.done / overall.total if overall.total else (overall.step / overall.steps if overall.steps else 0)
        info = f" {pct * 100:5.1f}%"
        if overall.total:
            info += f"  {_fmt_gb(overall.done)}/{_fmt_gb(overall.total)}"
            if speed and done < total:
                eta = (overall.total - overall.done) / speed
                info += f"  faltam ~{int(eta // 60)} min {int(eta % 60):02d} s"
        total_line = (f"  {c('1;38;5;197', ('Total (etapa ' + str(overall.step) + '/' + str(overall.steps) + ')').ljust(34))} "
                      f"{bar(pct, width, '38;5;197')}{c('1;97', info)}")
        if last["label"] is None:  # primeira vez: abre as duas linhas
            out(f"\n\n{file_line}\n{total_line}")
        elif new:  # arquivo novo: a linha anterior fica, a geral desce
            out(f"\r{ESC}2K{file_line}\n{ESC}2K{total_line}")
        else:
            out(f"{ESC}1A\r{ESC}2K{file_line}\n\r{ESC}2K{total_line}")
        last["label"] = label

    try:
        folder = installer.install(opt, progress, base)
    except installer.InstallError as exc:
        screen.message("")
        screen.message(c("1;38;5;203", f"  A instalação parou: {exc}"))
        screen.message(c("38;5;244", "  Rode a instalação de novo: os downloads continuam de onde pararam."))
    except OSError as exc:
        screen.message("")
        screen.message(c("1;38;5;203", f"  Erro de disco ou rede: {exc}"))
    else:
        screen.message("")
        screen.message("")
        screen.message(c("1;38;5;84", "  ✔ Instalação concluída."))
        screen.message(c("38;5;250", f"  Arquivos em {folder}"))
        screen.message(c("38;5;250", "  O settings.json já aponta para o modelo novo. Escolha \"Selecionar modo\" para começar."))
    screen.message(c("38;5;244", "  Pressione qualquer tecla para voltar ao menu."))
    out(f"{ESC}?25h")
    msvcrt.getwch()


def start_daemon(mode: str, screen: Screen) -> dict | None:
    log_path = new_log_path()
    cmd = [str(VENV_PYTHONW), "-m", "shadowheart.daemon", "--mode", mode, "--log", str(log_path)]
    base = DETACHED_PROCESS | CREATE_NEW_PROCESS_GROUP
    try:
        proc = subprocess.Popen(cmd, cwd=ROOT, creationflags=base | CREATE_BREAKAWAY_FROM_JOB, close_fds=True)
    except OSError:  # a janela atual nao permite "breakaway": inicia normalmente
        proc = subprocess.Popen(cmd, cwd=ROOT, creationflags=base, close_fds=True)

    deadline = time.time() + 15
    while time.time() < deadline:
        if proc.poll() is not None and proc.returncode != 0:
            if proc.returncode == 3:
                screen.message(c("38;5;220", "  O Shadowheart já está rodando. Conectando à sessão existente..."))
                return read_state()
            screen.message(c("38;5;203", f"  O daemon encerrou ao iniciar (código {proc.returncode})."))
            return None
        state = read_state()
        # Compara pelo log: o pythonw do venv inicia o interpretador real com outro PID.
        if state and Path(state.get("log", "")) == log_path:
            return state
        time.sleep(0.2)
    screen.message(c("38;5;203", "  O daemon não respondeu em 15 s."))
    return None


class SwitchMode(Exception):
    """Esc duas vezes: encerrar a sessao e voltar para a escolha de modo."""


def send_kill() -> bool:
    event = win.NamedEvent(KILL_EVENT_NAME, create=False)
    try:
        return event.set()
    finally:
        event.close()


def stop_session(screen: Screen, pid: int) -> None:
    """Encerra o daemon (como o Kill da bandeja) e espera ele sair."""
    screen.input_enabled = False
    screen.redraw()
    screen.message(c("38;5;220", "  Encerrando a sessão para trocar de modo..."))
    send_kill()
    deadline = time.time() + 20
    while win.process_alive(pid) and time.time() < deadline:
        time.sleep(0.2)
    if win.process_alive(pid):
        screen.message(c("38;5;203", "  A sessão não encerrou em 20 s; use Kill na bandeja."))


def follow(screen: Screen, state: dict) -> bool:
    """Mostra o log da sessao ao vivo. Devolve True se o usuario pediu para trocar de modo."""
    log_path = Path(state["log"])
    pid = int(state["pid"])
    screen.state = state
    screen.lines.clear()
    screen.cur_print = screen.answered = screen.failed = 0
    screen.buffer, screen.esc_at = "", 0.0
    screen.input_enabled = "ipc_port" in state
    screen.redraw()
    pos, partial = 0, ""
    last_alive_check = 0.0
    while True:
        screen.check_resize()
        if screen.input_enabled:
            try:
                read_keys(screen, state)
            except SwitchMode:
                stop_session(screen, pid)
                return True
        if log_path.exists():
            with open(log_path, "r", encoding="utf-8", errors="replace", newline="") as fh:
                fh.seek(pos)
                chunk = fh.read()
                pos = fh.tell()
            if chunk:
                parts = (partial + chunk).split("\n")
                partial = parts.pop()
                for line in parts:
                    screen.add(line.rstrip("\r"))
        now = time.time()
        if now - last_alive_check > 1:
            last_alive_check = now
            if not win.process_alive(pid):
                screen.input_enabled = False
                screen.redraw()
                screen.message(c("1;38;5;203", f"  {APP_NAME} encerrado.") + c("38;5;244", " Esta janela fecha em 5 s."))
                time.sleep(5)
                return False
        time.sleep(0.05)


def read_keys(screen: Screen, state: dict) -> None:
    """Le o que foi digitado na linha de pergunta (sem travar o loop dos logs)."""
    changed = False
    while msvcrt.kbhit():
        ch = msvcrt.getwch()
        if ch in ("\x00", "\xe0"):  # setas, F1... : ignora
            msvcrt.getwch()
        elif ch == "\x03":
            raise KeyboardInterrupt
        elif ch == "\r":
            submit(screen, state)
        elif ch == "\x08":
            screen.buffer = screen.buffer[:-1]
        elif ch == "\x1b":
            if screen.buffer:  # 1o uso do Esc: limpa o que foi digitado
                screen.buffer = ""
            elif time.time() - screen.esc_at <= ESC_CONFIRM_SECONDS:
                raise SwitchMode
            else:
                screen.esc_at = time.time()
                screen.note("Aperte Esc de novo para encerrar esta sessão e escolher o modo "
                            "(o modelo será recarregado).")
        elif ch >= " ":
            screen.buffer += ch
        changed = True
    if changed:
        screen.draw_input()


def submit(screen: Screen, state: dict) -> None:
    question = screen.buffer.strip()
    if not question:
        return
    if not screen.can_ask():
        screen.note("Ainda não dá para perguntar: " + (
            "tire um print primeiro." if screen.cur_print == 0
            else f"o print {screen.cur_print} ficou sem resposta; tire outro." if screen.failed == screen.cur_print
            else f"aguarde a resposta do print {screen.cur_print}."))
        return
    try:
        with Client(("127.0.0.1", int(state["ipc_port"])), authkey=bytes.fromhex(state["ipc_key"])) as conn:
            conn.send({"type": "followup", "print": screen.cur_print, "question": question})
            reply = conn.recv()
    except (OSError, EOFError, AuthenticationError) as exc:
        screen.note(f"Não consegui falar com o Shadowheart: {exc}")
        return
    if reply.get("ok"):
        screen.buffer = ""
    else:
        screen.note(f"Pergunta não enviada: {reply.get('error')}.")


def main() -> None:
    parser = argparse.ArgumentParser(description="Console do Shadowheart")
    parser.add_argument("--attach", action="store_true", help="só conecta a uma sessão já em execução")
    parser.add_argument("--kill", action="store_true", help="encerra o Shadowheart (mesmo efeito do Kill da bandeja)")
    args = parser.parse_args()

    if args.kill:
        sent = send_kill()
        print("Kill enviado ao Shadowheart." if sent else "Nenhuma sessão do Shadowheart em execução.")
        return

    sys.stdout.reconfigure(encoding="utf-8")
    win.prepare_console(APP_NAME)
    win.set_console_icon(str(ICON_ICO))

    refresh_launcher()
    screen = Screen(read_state())
    try:
        state = screen.state
        if state is None and args.attach:
            screen.redraw()
            screen.message(c("38;5;203", "  Nenhuma sessão do Shadowheart em execução."))
            time.sleep(4)
            return
        while True:
            if state is None:
                screen.state = None
                action = main_menu(screen)
                if action is None:
                    return
                if action == "install":
                    install_flow(screen)
                    continue
                if action == "settings":
                    settings_flow(screen)
                    continue
                check = check_model(screen)
                if check == "install":
                    install_flow(screen)
                    continue
                if check == "back":
                    continue
                mode = ask_mode(screen)
                if mode is None:
                    continue
                screen.message(c("38;5;244", "  Iniciando em segundo plano..."))
                state = start_daemon(mode, screen)
                if state is None:
                    screen.message(c("38;5;244", "  Pressione qualquer tecla para fechar."))
                    msvcrt.getwch()
                    return
            if not follow(screen, state):
                return
            state = None  # Esc duplo: sessao encerrada, volta para a escolha de modo
    except KeyboardInterrupt:
        pass
    finally:
        screen.restore()


if __name__ == "__main__":
    os.chdir(ROOT)
    main()
