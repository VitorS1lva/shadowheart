"""Caminhos do projeto. Tudo fica dentro da pasta do Shadowheart."""
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
CONFIG_DIR = ROOT / "config"
SETTINGS_FILE = CONFIG_DIR / "settings.json"
ENV_FILE = ROOT / ".env"  # senhas e caminhos deste PC (fora do git)
PROMPTS_FILE = CONFIG_DIR / "prompts.json"
ASSETS_DIR = ROOT / "assets"
ICON_PNG = ASSETS_DIR / "ninja_white.png"
ICON_ICO = ASSETS_DIR / "ninja_white.ico"
LOGS_DIR = ROOT / "logs"
CAPTURES_DIR = ROOT / "captures"
RUNTIME_DIR = ROOT / "runtime"
STATE_FILE = RUNTIME_DIR / "daemon.json"
LAST_REGION_FILE = RUNTIME_DIR / "last_region.json"
VENV_PYTHON = ROOT / ".venv" / "Scripts" / "python.exe"
VENV_PYTHONW = ROOT / ".venv" / "Scripts" / "pythonw.exe"

for _d in (LOGS_DIR, CAPTURES_DIR, RUNTIME_DIR):
    _d.mkdir(parents=True, exist_ok=True)


def desktop_dir() -> Path:
    """Area de trabalho real deste PC (respeita o redirecionamento do OneDrive)."""
    import ctypes
    buf = ctypes.create_unicode_buffer(260)
    if ctypes.windll.shell32.SHGetFolderPathW(None, 0x10, None, 0, buf) == 0 and buf.value:  # CSIDL_DESKTOPDIRECTORY
        return Path(buf.value)
    return Path.home() / "Desktop"


DESKTOP_TOKEN = "{desktop}"


def resolve_path(text: str) -> Path:
    """Caminho do settings.json -> caminho real. Aceita {desktop}/... (portatil entre PCs)
    e caminhos relativos a pasta do Shadowheart."""
    if text.startswith(DESKTOP_TOKEN):
        return desktop_dir() / text[len(DESKTOP_TOKEN):].lstrip("/\\")
    p = Path(text)
    return p if p.is_absolute() else ROOT / p


def portable_path(path: Path) -> str:
    """Caminho real -> texto portatil para o settings.json."""
    path = Path(path)
    for base, token in ((ROOT, ""), (desktop_dir(), DESKTOP_TOKEN + "/")):
        try:
            return token + path.relative_to(base).as_posix()
        except ValueError:
            continue
    return path.as_posix()
