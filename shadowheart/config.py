"""Leitura da configuracao. Relida a cada print: editou, vale no proximo.

Duas fontes, mescladas sobre DEFAULT_SETTINGS:
- config/settings.json: preferencias comuns, versionadas no git (sem segredos);
- .env na raiz do projeto: senhas e caminhos deste PC (ENV_KEYS). Fica so local (fora do git)
  e tem prioridade sobre o settings.json.
"""
import json
from pathlib import Path

from .paths import ENV_FILE, PROMPTS_FILE, SETTINGS_FILE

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
    "rentry": {"enabled": False, "base_url": "https://rentry.co", "slug": "",
               "edit_code": "", "captcha_code": "", "timeout_seconds": 15,
               "header_image": "https://raw.githubusercontent.com/VitorS1lva/shadowheart/main/assets/rentry_header.png"},
    "server": {
        "autostart": True, "exe": "server/llama.cpp/llama-server.exe", "model": "", "mmproj": "",
        "alias": "local-model", "host": "127.0.0.1", "port": 8080, "gpu_layers": 999, "context": 16384,
        "kv_cache_type": "q8_0", "mtp": False, "extra_args": [], "ready_timeout_seconds": 180,
    },
}

# Parametros que moram no .env: (caminho no settings, variavel, tipo, explicacao)
ENV_KEYS: list[tuple[tuple[str, ...], str, str, str]] = [
    (("rentry", "enabled"), "RENTRY_ENABLED", "bool", "Publicar as respostas no rentry.co (true/false)"),
    (("rentry", "slug"), "RENTRY_SLUG", "str", "Pagina: rentry.co/<slug>"),
    (("rentry", "edit_code"), "RENTRY_EDIT_CODE", "str", "Senha da pagina do rentry"),
    (("rentry", "captcha_code"), "RENTRY_CAPTCHA_CODE", "str", "Codigo do captcha do rentry (se ele bloquear)"),
    (("llm", "api_key"), "LLM_API_KEY", "str", "Chave da API da IA (so para servidores com chave)"),
    (("server", "exe"), "SERVER_EXE", "str", "Caminho do llama-server.exe neste PC"),
    (("server", "model"), "SERVER_MODEL", "str", "Caminho do modelo .gguf neste PC"),
    (("server", "mmproj"), "SERVER_MMPROJ", "str", "Caminho do arquivo de visao (mmproj) neste PC"),
]
ENV_BY_PATH = {path: (var, kind) for path, var, kind, _ in ENV_KEYS}


def _merge(base: dict, extra: dict) -> dict:
    out = dict(base)
    for key, value in extra.items():
        out[key] = _merge(out[key], value) if isinstance(value, dict) and isinstance(out.get(key), dict) else value
    return out


def _read(path: Path) -> dict:
    with open(path, encoding="utf-8-sig") as fh:
        return json.load(fh)


# ---------- .env ----------
def _env_template() -> str:
    lines = ["# Configuracoes deste PC (senhas e caminhos). NAO vai para o git.",
             "# Edite aqui ou pelo menu Configuracoes do Shadowheart. Linha vazia depois do = usa o settings.json.",
             ""]
    for _path, var, _kind, desc in ENV_KEYS:
        lines += [f"# {desc}", f"{var}="]
    return "\n".join(lines) + "\n"


def ensure_env() -> None:
    """Cria o .env com todas as chaves (vazias) se ele ainda nao existir."""
    if not ENV_FILE.exists():
        try:
            ENV_FILE.write_text(_env_template(), encoding="utf-8")
        except OSError:
            pass


def read_env() -> dict[str, str]:
    values: dict[str, str] = {}
    try:
        text = ENV_FILE.read_text(encoding="utf-8-sig")
    except OSError:
        return values
    for line in text.splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, _, value = line.partition("=")
        value = value.strip()
        if len(value) >= 2 and value[0] == value[-1] and value[0] in "\"'":
            value = value[1:-1]
        values[key.strip()] = value
    return values


def _env_value(kind: str, text: str):
    if kind == "bool":
        return text.strip().lower() in ("1", "true", "sim", "yes", "on", "ligado")
    return text


def _env_text(value) -> str:
    if isinstance(value, bool):
        return "true" if value else "false"
    text = str(value)
    return f'"{text}"' if text != text.strip() or "#" in text else text


def write_env(var: str, value) -> None:
    """Atualiza (ou acrescenta) uma variavel no .env, mantendo comentarios e o resto."""
    ensure_env()
    lines = ENV_FILE.read_text(encoding="utf-8-sig").splitlines() if ENV_FILE.exists() else []
    new_line = f"{var}={_env_text(value)}"
    for i, line in enumerate(lines):
        if line.strip().partition("=")[0].strip() == var and not line.strip().startswith("#"):
            lines[i] = new_line
            break
    else:
        lines.append(new_line)
    tmp = ENV_FILE.with_suffix(".tmp")
    tmp.write_text("\n".join(lines) + "\n", encoding="utf-8")
    tmp.replace(ENV_FILE)


def _set(data: dict, path: tuple[str, ...], value) -> None:
    node = data
    for key in path[:-1]:
        node = node.setdefault(key, {})
    node[path[-1]] = value


def _migrate_to_env(data: dict) -> dict:
    """settings.json antigo com senhas/caminhos: move para o .env e limpa do json."""
    env = read_env()
    moved = False
    for path, var, _kind, _desc in ENV_KEYS:
        value = get_setting(data, path)
        default = get_setting(DEFAULT_SETTINGS, path)
        if value in (None, "", default):
            continue
        if not env.get(var):
            write_env(var, value)
        _set(data, path, default)
        moved = True
    if moved:
        _write_json(data)
    return data


# ---------- settings ----------
def _write_json(data: dict) -> None:
    tmp = SETTINGS_FILE.with_suffix(".tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    tmp.replace(SETTINGS_FILE)


def load_settings() -> dict:
    ensure_env()
    data = _read(SETTINGS_FILE) if SETTINGS_FILE.exists() else {}
    if data:
        data = _migrate_to_env(data)
    settings = _merge(DEFAULT_SETTINGS, data)
    env = read_env()
    for path, var, kind, _desc in ENV_KEYS:
        if env.get(var, "") != "":
            _set(settings, path, _env_value(kind, env[var]))
    return settings


def load_prompts() -> dict:
    data = _read(PROMPTS_FILE)
    if not data.get("system") and not data.get("user"):
        raise ValueError(f"{PROMPTS_FILE.name} precisa ter 'system' e/ou 'user'.")
    return data


def save_setting(path: tuple[str, ...], value) -> None:
    """Grava um valor: no .env se for sensivel ou deste PC, senao no settings.json."""
    if path in ENV_BY_PATH:
        write_env(ENV_BY_PATH[path][0], value)
        return
    data = _read(SETTINGS_FILE) if SETTINGS_FILE.exists() else {}
    _set(data, path, value)
    _write_json(data)


def get_setting(settings: dict, path: tuple[str, ...]):
    node = settings
    for key in path:
        node = node.get(key) if isinstance(node, dict) else None
    return node
