"""Captura de tela.

Modo visivel: uma camada escura cobre todos os monitores e o usuario arrasta uma caixa.
Modo incognito: nada aparece na tela; a regiao vem de settings.json
("monitor", "all", "last" ou [x, y, largura, altura]).
"""
import json
import tkinter as tk
from typing import Callable

from PIL import Image, ImageGrab

from . import win
from .paths import LAST_REGION_FILE

Region = tuple[int, int, int, int]  # x, y, largura, altura (pixels reais da tela)


def grab(region: Region) -> Image.Image:
    x, y, w, h = region
    return ImageGrab.grab(bbox=(x, y, x + w, y + h), all_screens=True)


def save_last_region(region: Region) -> None:
    LAST_REGION_FILE.write_text(json.dumps(list(region)), encoding="utf-8")


class CornerSelector:
    """Selecao invisivel: o 1o atalho marca um canto (posicao do mouse), o 2o marca o oposto.
    Nada e desenhado na tela."""

    MIN_SIZE = 6

    def __init__(self):
        self.first: tuple[int, int] | None = None
        self.first_at = 0.0

    def press(self, point: tuple[int, int], now: float, timeout: float) -> tuple[str, object]:
        """Devolve ("first", ponto), ("expired", ponto), ("small", regiao) ou ("region", regiao)."""
        if self.first is None:
            self.first, self.first_at = point, now
            return "first", point
        if now - self.first_at > timeout:
            self.first, self.first_at = point, now
            return "expired", point
        (x1, y1), (x2, y2) = self.first, point
        self.first = None
        region = (min(x1, x2), min(y1, y2), abs(x2 - x1), abs(y2 - y1))
        if region[2] < self.MIN_SIZE or region[3] < self.MIN_SIZE:
            return "small", region
        return "region", region


def incognito_region(setting) -> tuple[Region, str]:
    """Devolve (regiao, descricao) para o modo incognito."""
    if isinstance(setting, list) and len(setting) == 4:
        return tuple(int(v) for v in setting), "regiao fixa do settings.json"
    if setting == "all":
        return win.virtual_screen(), "todos os monitores"
    if setting == "last" and LAST_REGION_FILE.exists():
        try:
            return tuple(json.loads(LAST_REGION_FILE.read_text(encoding="utf-8"))), "ultima regiao selecionada"
        except (ValueError, TypeError):
            pass
    return win.monitor_under_cursor(), "monitor onde esta o mouse"


class SelectionOverlay:
    """Camada de selecao (modo visivel). Chama on_done(regiao) ou on_done(None) se cancelar."""

    MIN_SIZE = 6

    def __init__(self, root: tk.Tk, on_done: Callable[[Region | None], None]):
        self.root = root
        self.on_done = on_done
        self.start = None
        self.rect = None
        self.vx, self.vy, vw, vh = win.virtual_screen()

        self.top = tk.Toplevel(root)
        self.top.overrideredirect(True)
        self.top.attributes("-topmost", True)
        self.top.attributes("-alpha", 0.30)
        self.top.configure(bg="black", cursor="crosshair")
        # "+-1920+0" (e nao "-1920"): no Tk um "-" sozinho conta a partir da borda direita.
        self.top.geometry(f"{vw}x{vh}+{self.vx}+{self.vy}")

        self.canvas = tk.Canvas(self.top, bg="black", highlightthickness=0, cursor="crosshair")
        self.canvas.pack(fill="both", expand=True)
        mx, my, mw, _ = win.monitor_under_cursor()
        self.canvas.create_text(mx - self.vx + mw // 2, my - self.vy + 40, fill="white",
                                font=("Segoe UI", 16, "bold"),
                                text="Arraste para selecionar a área  •  Esc cancela")

        self.canvas.bind("<ButtonPress-1>", self._press)
        self.canvas.bind("<B1-Motion>", self._drag)
        self.canvas.bind("<ButtonRelease-1>", self._release)
        self.top.bind("<Escape>", lambda _e: self._finish(None))
        self.top.bind("<ButtonPress-3>", lambda _e: self._finish(None))

        self.top.update_idletasks()
        self.top.deiconify()
        self.top.lift()
        self.top.focus_force()
        self.top.grab_set()

    def _press(self, event) -> None:
        self.start = (event.x_root, event.y_root)
        if self.rect:
            self.canvas.delete(self.rect)
        self.rect = self.canvas.create_rectangle(event.x, event.y, event.x, event.y,
                                                 outline="#ff3b3b", width=3, fill="white")

    def _drag(self, event) -> None:
        if self.start and self.rect:
            sx, sy = self.start[0] - self.vx, self.start[1] - self.vy
            self.canvas.coords(self.rect, sx, sy, event.x, event.y)

    def _release(self, event) -> None:
        if not self.start:
            return
        x1, y1 = self.start
        x2, y2 = event.x_root, event.y_root
        region = (min(x1, x2), min(y1, y2), abs(x2 - x1), abs(y2 - y1))
        if region[2] < self.MIN_SIZE or region[3] < self.MIN_SIZE:
            self._finish(None)
        else:
            self._finish(region)

    def _finish(self, region: Region | None) -> None:
        try:
            self.top.grab_release()
        except tk.TclError:
            pass
        self.top.destroy()
        # Espera a camada sumir da tela antes de tirar o print.
        self.root.after(150, lambda: self.on_done(region))
