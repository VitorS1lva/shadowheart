"""Leitura dos JSON de configuracao. Relidos a cada print: editou, vale no proximo."""
import json
from pathlib import Path

from .paths import PROMPTS_FILE, SETTINGS_FILE

SETTINGS_EXAMPLE = SETTINGS_FILE.with_name("settings.example.json")

DEFAULT_SETTINGS = {
    "hotkey": "shift+del",
    "hotkey_incognito": "shift",
    "shift_tap_max_ms": 400,
    "llm": {
        "base_url": "http://127.0.0.1:8080/v1",
        "api_key": "",
        "model": "auto",
        "model_match": "qwen3.8",
        "temperature": 0.2,
        "max_tokens": 4096,
        "timeout_seconds": 300,
        "disable_thinking": True,
    },
    "capture": {"max_image_side": 1600, "save_captures": True, "incognito_region": "corners",
                "corner_timeout_seconds": 20},
    "rentry": {"enabled": False, "base_url": "https://rentry.co", "slug": "shadowheart",
               "edit_code": "", "captcha_code": "", "timeout_seconds": 15},
    "server": {
        "autostart": False, "exe": "server/llama.cpp/llama-server.exe", "model": "", "mmproj": "",
        "alias": "local-model", "host": "127.0.0.1", "port": 8080, "gpu_layers": 999, "context": 16384,
        "kv_cache_type": "q8_0", "mtp": False, "extra_args": [], "ready_timeout_seconds": 180,
    },
}


def _merge(base: dict, extra: dict) -> dict:
    out = dict(base)
    for key, value in extra.items():
        out[key] = _merge(out[key], value) if isinstance(value, dict) and isinstance(out.get(key), dict) else value
    return out


def _read(path: Path) -> dict:
    with open(path, encoding="utf-8-sig") as fh:
        return json.load(fh)


def load_settings() -> dict:
    if not SETTINGS_FILE.exists() and SETTINGS_EXAMPLE.exists():  # primeira vez: copia o modelo sem senhas
        try:
            SETTINGS_FILE.write_text(SETTINGS_EXAMPLE.read_text(encoding="utf-8-sig"), encoding="utf-8")
        except OSError:
            pass
    return _merge(DEFAULT_SETTINGS, _read(SETTINGS_FILE)) if SETTINGS_FILE.exists() else DEFAULT_SETTINGS


def load_prompts() -> dict:
    data = _read(PROMPTS_FILE)
    if not data.get("system") and not data.get("user"):
        raise ValueError(f"{PROMPTS_FILE.name} precisa ter 'system' e/ou 'user'.")
    return data


def save_setting(path: tuple[str, ...], value) -> None:
    """Grava um unico valor no settings.json (ex.: ("rentry", "slug")), sem mexer no resto."""
    data = _read(SETTINGS_FILE) if SETTINGS_FILE.exists() else {}
    node = data
    for key in path[:-1]:
        node = node.setdefault(key, {})
    node[path[-1]] = value
    tmp = SETTINGS_FILE.with_suffix(".tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    tmp.replace(SETTINGS_FILE)


def get_setting(settings: dict, path: tuple[str, ...]):
    node = settings
    for key in path:
        node = node.get(key) if isinstance(node, dict) else None
    return node
