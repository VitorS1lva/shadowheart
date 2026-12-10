"""Chamadas diretas a API do Windows (ctypes), sem dependencias extras."""
import ctypes
import threading
import time
from ctypes import wintypes
from typing import Callable

user32 = ctypes.WinDLL("user32", use_last_error=True)
kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)

MOD_SHIFT = 0x0004
MOD_CONTROL = 0x0002
MOD_ALT = 0x0001
MOD_WIN = 0x0008
MOD_NOREPEAT = 0x4000
WM_HOTKEY = 0x0312
WM_QUIT = 0x0012
ERROR_ALREADY_EXISTS = 183
SYNCHRONIZE = 0x00100000
PROCESS_QUERY_LIMITED_INFORMATION = 0x1000
STILL_ACTIVE = 259

VK_CODES = {
    "delete": 0x2E, "del": 0x2E, "insert": 0x2D, "ins": 0x2D, "home": 0x24, "end": 0x23,
    "pageup": 0x21, "pagedown": 0x22, "space": 0x20, "enter": 0x0D, "tab": 0x09,
    "printscreen": 0x2C, "pause": 0x13, "escape": 0x1B, "esc": 0x1B,
    **{f"f{i}": 0x6F + i for i in range(1, 25)},
}
MODIFIERS = {"shift": MOD_SHIFT, "ctrl": MOD_CONTROL, "control": MOD_CONTROL, "alt": MOD_ALT, "win": MOD_WIN}


def set_dpi_aware() -> None:
    """Coordenadas em pixels reais, para a selecao bater com o print."""
    try:
        user32.SetProcessDpiAwarenessContext(ctypes.c_void_p(-4))  # PER_MONITOR_AWARE_V2
    except Exception:
        try:
            ctypes.windll.shcore.SetProcessDpiAwareness(2)
        except Exception:
            user32.SetProcessDPIAware()


def parse_hotkey(text: str) -> tuple[int, int]:
    """'shift+del' -> (modificadores, virtual key)."""
    mods, vk = 0, None
    for part in (p.strip().lower() for p in text.split("+")):
        if part in MODIFIERS:
            mods |= MODIFIERS[part]
        elif part in VK_CODES:
            vk = VK_CODES[part]
        elif len(part) == 1 and part.isalnum():
            vk = ord(part.upper())
        else:
            raise ValueError(f"Tecla desconhecida no atalho: {part!r}")
    if vk is None:
        raise ValueError(f"Atalho sem tecla principal: {text!r}")
    return mods, vk


class HotkeyListener(threading.Thread):
    """Registra um atalho global e chama on_press a cada acionamento."""

    def __init__(self, hotkey: str, on_press: Callable[[], None], on_error: Callable[[str], None]):
        super().__init__(name="hotkey", daemon=True)
        self.hotkey = hotkey
        self.on_press = on_press
        self.on_error = on_error
        self._thread_id = 0
        self.ready = threading.Event()
        self.ok = False

    def run(self) -> None:
        self._thread_id = kernel32.GetCurrentThreadId()
        try:
            mods, vk = parse_hotkey(self.hotkey)
        except ValueError as exc:
            self.on_error(str(exc))
            self.ready.set()
            return
        if not user32.RegisterHotKey(None, 1, mods | MOD_NOREPEAT, vk):
            err = ctypes.get_last_error()
            self.on_error(f"Nao foi possivel registrar o atalho {self.hotkey} (erro {err}). "
                          "Outro programa pode estar usando essa combinacao.")
            self.ready.set()
            return
        self.ok = True
        self.ready.set()
        msg = wintypes.MSG()
        try:
            while user32.GetMessageW(ctypes.byref(msg), None, 0, 0) > 0:
                if msg.message == WM_HOTKEY:
                    self.on_press()
        finally:
            user32.UnregisterHotKey(None, 1)

    def stop(self) -> None:
        if self._thread_id:
            user32.PostThreadMessageW(self._thread_id, WM_QUIT, 0, 0)


WH_KEYBOARD_LL = 13
WH_MOUSE_LL = 14
WM_KEYDOWN, WM_KEYUP, WM_SYSKEYDOWN, WM_SYSKEYUP = 0x0100, 0x0101, 0x0104, 0x0105
MOUSE_DOWNS = {0x0201, 0x0204, 0x0207, 0x020B}  # botoes esquerdo, direito, meio, X
SHIFT_VKS = {0x10, 0xA0, 0xA1}
HOOKPROC = ctypes.WINFUNCTYPE(ctypes.c_ssize_t, ctypes.c_int, wintypes.WPARAM, wintypes.LPARAM)


class _KBDLLHOOKSTRUCT(ctypes.Structure):
    _fields_ = [("vkCode", wintypes.DWORD), ("scanCode", wintypes.DWORD), ("flags", wintypes.DWORD),
                ("time", wintypes.DWORD), ("dwExtraInfo", ctypes.c_size_t)]


class ShiftTapListener(threading.Thread):
    """Dispara on_press quando o Shift e apertado e solto sozinho, rapido.

    Nao dispara se outra tecla ou um botao do mouse for usado com o Shift apertado
    (maiusculas, Shift+clique...). As teclas seguem normalmente para os outros programas."""

    def __init__(self, on_press: Callable[[], None], on_error: Callable[[str], None], max_ms: int = 400):
        super().__init__(name="shift-tap", daemon=True)
        self.on_press = on_press
        self.on_error = on_error
        self.max_ms = max_ms
        self._thread_id = 0
        self.ready = threading.Event()
        self.ok = False
        self._down_at: float | None = None
        self._spoiled = False

    def _kb(self, code, wparam, lparam):
        if code == 0:
            kb = ctypes.cast(lparam, ctypes.POINTER(_KBDLLHOOKSTRUCT)).contents
            is_down = wparam in (WM_KEYDOWN, WM_SYSKEYDOWN)
            if kb.vkCode in SHIFT_VKS:
                if is_down:
                    if self._down_at is None:  # ignora a repeticao de tecla segurada
                        self._down_at, self._spoiled = time.monotonic(), False
                elif self._down_at is not None:
                    held_ms = (time.monotonic() - self._down_at) * 1000
                    fire = not self._spoiled and held_ms <= self.max_ms
                    self._down_at = None
                    if fire:
                        self.on_press()
            elif is_down and self._down_at is not None:
                self._spoiled = True  # Shift usado junto com outra tecla
        return user32.CallNextHookEx(None, code, wparam, lparam)

    def _mouse(self, code, wparam, lparam):
        if code == 0 and wparam in MOUSE_DOWNS and self._down_at is not None:
            self._spoiled = True  # Shift+clique
        return user32.CallNextHookEx(None, code, wparam, lparam)

    def run(self) -> None:
        self._thread_id = kernel32.GetCurrentThreadId()
        user32.SetWindowsHookExW.restype = wintypes.HHOOK
        user32.SetWindowsHookExW.argtypes = (ctypes.c_int, HOOKPROC, wintypes.HINSTANCE, wintypes.DWORD)
        user32.CallNextHookEx.restype = ctypes.c_ssize_t
        user32.CallNextHookEx.argtypes = (wintypes.HHOOK, ctypes.c_int, wintypes.WPARAM, wintypes.LPARAM)
        kernel32.GetModuleHandleW.restype = wintypes.HMODULE
        self._kb_proc, self._mouse_proc = HOOKPROC(self._kb), HOOKPROC(self._mouse)  # manter referencias
        hmod = kernel32.GetModuleHandleW(None)
        kb_hook = user32.SetWindowsHookExW(WH_KEYBOARD_LL, self._kb_proc, hmod, 0)
        mouse_hook = user32.SetWindowsHookExW(WH_MOUSE_LL, self._mouse_proc, hmod, 0)
        if not kb_hook:
            self.on_error(f"Não foi possível monitorar a tecla Shift (erro {ctypes.get_last_error()}).")
            self.ready.set()
            return
        self.ok = True
        self.ready.set()
        msg = wintypes.MSG()
        try:
            while user32.GetMessageW(ctypes.byref(msg), None, 0, 0) > 0:
                pass
        finally:
            user32.UnhookWindowsHookEx(kb_hook)
            if mouse_hook:
                user32.UnhookWindowsHookEx(mouse_hook)

    def stop(self) -> None:
        if self._thread_id:
            user32.PostThreadMessageW(self._thread_id, WM_QUIT, 0, 0)


class SingleInstance:
    """Mutex nomeado: impede dois daemons ao mesmo tempo."""

    def __init__(self, name: str):
        kernel32.CreateMutexW.restype = wintypes.HANDLE
        self.handle = kernel32.CreateMutexW(None, False, name)
        self.already_running = ctypes.get_last_error() == ERROR_ALREADY_EXISTS


class NamedEvent:
    """Evento nomeado do Windows: outro processo pode sinalizar o daemon (usado pelo --kill)."""

    def __init__(self, name: str, create: bool = True):
        kernel32.CreateEventW.restype = wintypes.HANDLE
        kernel32.OpenEventW.restype = wintypes.HANDLE
        if create:
            self.handle = kernel32.CreateEventW(None, True, False, name)
        else:
            self.handle = kernel32.OpenEventW(0x0002 | SYNCHRONIZE, False, name)  # EVENT_MODIFY_STATE

    def set(self) -> bool:
        return bool(self.handle) and bool(kernel32.SetEvent(self.handle))

    def wait(self) -> None:
        kernel32.WaitForSingleObject(self.handle, 0xFFFFFFFF)

    def close(self) -> None:
        """Solta o handle. Importante: um handle aberto mantem o evento vivo e sinalizado,
        e o proximo daemon herdaria o Kill e fecharia assim que abrisse."""
        if self.handle:
            kernel32.CloseHandle(self.handle)
            self.handle = None


def process_alive(pid: int) -> bool:
    kernel32.OpenProcess.restype = wintypes.HANDLE
    handle = kernel32.OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, False, pid)
    if not handle:
        return False
    try:
        code = wintypes.DWORD()
        if not kernel32.GetExitCodeProcess(handle, ctypes.byref(code)):
            return False
        return code.value == STILL_ACTIVE
    finally:
        kernel32.CloseHandle(handle)


def virtual_screen() -> tuple[int, int, int, int]:
    """(x, y, largura, altura) de todos os monitores juntos."""
    return (user32.GetSystemMetrics(76), user32.GetSystemMetrics(77),
            user32.GetSystemMetrics(78), user32.GetSystemMetrics(79))


def cursor_pos() -> tuple[int, int]:
    pt = wintypes.POINT()
    user32.GetCursorPos(ctypes.byref(pt))
    return pt.x, pt.y


class _MONITORINFO(ctypes.Structure):
    _fields_ = [("cbSize", wintypes.DWORD), ("rcMonitor", wintypes.RECT),
                ("rcWork", wintypes.RECT), ("dwFlags", wintypes.DWORD)]


def monitor_under_cursor() -> tuple[int, int, int, int]:
    """(x, y, largura, altura) do monitor onde esta o mouse."""
    pt = wintypes.POINT()
    user32.GetCursorPos(ctypes.byref(pt))
    user32.MonitorFromPoint.restype = wintypes.HMONITOR
    hmon = user32.MonitorFromPoint(pt, 2)  # MONITOR_DEFAULTTONEAREST
    info = _MONITORINFO()
    info.cbSize = ctypes.sizeof(_MONITORINFO)
    user32.GetMonitorInfoW(hmon, ctypes.byref(info))
    r = info.rcMonitor
    return r.left, r.top, r.right - r.left, r.bottom - r.top


# ---------- console ----------
STD_OUTPUT_HANDLE = -11
STD_INPUT_HANDLE = -10
ENABLE_VIRTUAL_TERMINAL_PROCESSING = 0x0004
ENABLE_QUICK_EDIT_MODE = 0x0040
ENABLE_EXTENDED_FLAGS = 0x0080


def prepare_console(title: str) -> None:
    """UTF-8, cores ANSI e sem QuickEdit (clicar no console nao congela os logs)."""
    kernel32.SetConsoleOutputCP(65001)
    kernel32.SetConsoleCP(65001)
    kernel32.SetConsoleTitleW(title)
    out = kernel32.GetStdHandle(STD_OUTPUT_HANDLE)
    mode = wintypes.DWORD()
    if kernel32.GetConsoleMode(out, ctypes.byref(mode)):
        kernel32.SetConsoleMode(out, mode.value | ENABLE_VIRTUAL_TERMINAL_PROCESSING)
    inp = kernel32.GetStdHandle(STD_INPUT_HANDLE)
    if kernel32.GetConsoleMode(inp, ctypes.byref(mode)):
        kernel32.SetConsoleMode(inp, (mode.value | ENABLE_EXTENDED_FLAGS) & ~ENABLE_QUICK_EDIT_MODE)


def set_console_icon(ico_path: str) -> None:
    """Coloca o ninja como icone da janela do console (quando a janela e do conhost)."""
    kernel32.GetConsoleWindow.restype = wintypes.HWND
    hwnd = kernel32.GetConsoleWindow()
    if not hwnd:
        return
    user32.LoadImageW.restype = wintypes.HANDLE
    user32.SendMessageW.argtypes = (wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM)
    for size, kind in ((16, 0), (32, 1)):  # ICON_SMALL, ICON_BIG
        hicon = user32.LoadImageW(None, ico_path, 1, size, size, 0x10)  # IMAGE_ICON, LR_LOADFROMFILE
        if hicon:
            user32.SendMessageW(hwnd, 0x0080, kind, hicon)  # WM_SETICON
