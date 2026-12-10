"""Instalacao guiada: baixa o llama.cpp (Vulkan) e um modelo com visao para uma pasta na
area de trabalho, confere as dependencias do Python e aponta o settings.json para la.

Downloads retomaveis: o arquivo vai para <nome>.part e so e renomeado quando o tamanho bate.
"""
import json
import shutil
import subprocess
import sys
import time
import urllib.error
import urllib.request
import zipfile
from dataclasses import dataclass
from pathlib import Path
from typing import Callable

from .paths import ROOT, SETTINGS_FILE, desktop_dir, portable_path

LLAMA_BUILD = "b13132"
LLAMA_ZIP_URL = (f"https://github.com/ggml-org/llama.cpp/releases/download/{LLAMA_BUILD}/"
                 f"llama-{LLAMA_BUILD}-bin-win-vulkan-x64.zip")
HF = "https://huggingface.co/{repo}/resolve/main/{path}"
USER_AGENT = "Shadowheart-installer"
CHUNK = 1 << 20  # 1 MiB

Progress = Callable[[str, int, int, float], None]  # (rotulo, baixado, total, bytes/s)
# Progresso da instalacao inteira: (rotulo, baixado, total, bytes/s, Overall)
InstallProgress = Callable[[str, int, int, float, "Overall"], None]


@dataclass
class Overall:
    """Andamento geral: bytes de todos os downloads e etapa atual."""
    done: int = 0
    total: int = 0
    step: int = 0
    steps: int = 0


@dataclass(frozen=True)
class ModelOption:
    key: str
    title: str
    uses: str          # para que serve (mostrado no menu)
    hardware: str      # placa de video recomendada
    repo: str
    file: str
    mmproj: str
    size_gb: float     # modelo + mmproj, aproximado
    mtp: bool
    abliterated: bool


MODELS: list[ModelOption] = [
    ModelOption(
        "full", "Qwen3.8 27B — Completa",
        "Código, inglês, português e raciocínio: todas as anteriores, com a melhor precisão. "
        "Pode recusar temas sensíveis.",
        "GPU com 16 GB de VRAM ou mais",
        "unsloth/Qwen3.8-27B-GGUF", "Qwen3.8-27B-UD-Q3_K_XL.gguf", "mmproj-F16.gguf",
        14.0, False, False),
    ModelOption(
        "full-abl", "Qwen3.8 27B — Completa Abliterated",
        "Código, inglês, português e raciocínio: todas as anteriores, sem recusas. "
        "É o modelo usado no desenvolvimento do Shadowheart (com MTP, responde mais rápido).",
        "GPU com 16 GB de VRAM ou mais",
        "hotdogs/Qwen3.8-27B-abliterated-MTP-GGUF", "Qwen3.8-27B-abliterated-mtp-IQ3_M.gguf",
        "mmproj-Qwen3.8-27B-GGUF.gguf", 13.7, True, True),
    ModelOption(
        "light", "Qwen3.8 27B — Leve (PC mais fraco)",
        "Perguntas rápidas em português e inglês e códigos curtos. "
        "Erra mais em contas longas e em códigos grandes. Pode recusar temas sensíveis.",
        "GPU com 8 a 10 GB de VRAM",
        "unsloth/Qwen3.8-27B-GGUF", "Qwen3.8-27B-UD-IQ2_XXS.gguf", "mmproj-F16.gguf",
        8.1, False, False),
    ModelOption(
        "light-abl", "Qwen3.8 27B — Leve Abliterated (PC mais fraco)",
        "Perguntas rápidas em português e inglês e códigos curtos, sem recusas. "
        "Erra mais em contas longas e em códigos grandes.",
        "GPU com 10 GB de VRAM",
        "huihui-ai/Huihui-Qwen3.8-27B-abliterated-GGUF", "Huihui-Qwen3.8-27B-abliterated-UD-IQ2_S.gguf",
        "mmproj-model-bf16.gguf", 9.3, False, True),
    ModelOption(
        "notebook", "Qwen3.5 9B — Notebook",
        "Matérias de faculdade (cálculo, física, química, biologia, direito, história), "
        "inglês, português e códigos do dia a dia. Bom equilíbrio entre acerto e velocidade.",
        "Notebook com 16 GB de RAM; placa de vídeo de 6 GB ou mais deixa bem mais rápido",
        "unsloth/Qwen3.5-9B-GGUF", "Qwen3.5-9B-Q4_K_M.gguf", "mmproj-F16.gguf",
        6.6, False, False),
    ModelOption(
        "notebook-lite", "Qwen3.5 4B — Notebook simples",
        "Perguntas de faculdade e escola, inglês e português, e explicações curtas. "
        "Roda até sem placa de vídeo; erra mais em contas longas e códigos grandes.",
        "Notebook com 8 GB de RAM (funciona só com o processador, mais devagar)",
        "unsloth/Qwen3.5-4B-GGUF", "Qwen3.5-4B-Q4_K_M.gguf", "mmproj-F16.gguf",
        3.4, False, False),
]


class InstallError(RuntimeError):
    pass


def install_dir() -> Path:
    return desktop_dir() / "Shadowheart"


def model_paths(opt: ModelOption, base: Path) -> tuple[Path, Path]:
    folder = base / "modelos" / opt.repo.replace("/", "__")
    return folder / opt.file, folder / opt.mmproj


def free_gb(path: Path) -> float:
    probe = path
    while not probe.exists():
        probe = probe.parent
    return shutil.disk_usage(probe).free / 1e9


def _open(url: str, start: int = 0, timeout: float = 30):
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    if start:
        req.add_header("Range", f"bytes={start}-")
    return urllib.request.urlopen(req, timeout=timeout)


def download(url: str, dest: Path, label: str, progress: Progress) -> None:
    """Baixa com retomada. Se dest ja existe completo, nao baixa de novo."""
    dest.parent.mkdir(parents=True, exist_ok=True)
    if dest.exists():  # so existe sem .part quando o download terminou com o tamanho certo
        progress(f"{label}: já baixado", 1, 1, 0)
        return
    part = dest.with_name(dest.name + ".part")
    for attempt in range(1, 6):
        start = part.stat().st_size if part.exists() else 0
        try:
            with _open(url, start) as resp:
                if start and resp.status != 206:  # servidor ignorou o Range: recomeca
                    start = 0
                length = int(resp.headers.get("Content-Length") or 0)
                total = start + length if length else 0
                t0, done_since = time.monotonic(), 0
                with open(part, "ab" if start else "wb") as fh:
                    done = start
                    while chunk := resp.read(CHUNK):
                        fh.write(chunk)
                        done += len(chunk)
                        done_since += len(chunk)
                        elapsed = time.monotonic() - t0
                        progress(label, done, total, done_since / elapsed if elapsed > 0 else 0)
            if total and part.stat().st_size != total:
                raise InstallError(f"download incompleto ({part.stat().st_size} de {total} bytes)")
            part.replace(dest)
            return
        except urllib.error.HTTPError as exc:
            if exc.code == 416 and part.exists():  # .part ja esta completo
                part.replace(dest)
                return
            if exc.code in (401, 403, 404):
                raise InstallError(f"{label}: o servidor recusou o download (HTTP {exc.code}) em {url}") from exc
            err = exc
        except (urllib.error.URLError, TimeoutError, OSError, InstallError) as exc:
            err = exc
        progress(f"{label} (falhou, tentativa {attempt + 1} de 5 em 5 s)", 0, 0, 0)
        time.sleep(5)
    raise InstallError(f"{label}: não foi possível baixar depois de 5 tentativas ({err})")


def remote_size(url: str) -> int:
    try:
        req = urllib.request.Request(url, method="HEAD", headers={"User-Agent": USER_AGENT})
        with urllib.request.urlopen(req, timeout=20) as resp:
            return int(resp.headers.get("Content-Length") or 0)
    except (urllib.error.URLError, TimeoutError, OSError, ValueError):
        return 0


def install_llama(base: Path, progress: Progress) -> Path:
    target = base / "llama.cpp"
    exe = target / "llama-server.exe"
    if exe.exists():
        progress("llama.cpp já instalado", 1, 1, 0)
        return exe
    zip_path = base / "downloads" / LLAMA_ZIP_URL.rsplit("/", 1)[1]
    download(LLAMA_ZIP_URL, zip_path, f"llama.cpp {LLAMA_BUILD} (Vulkan)", progress)
    progress("Extraindo o llama.cpp", 0, 0, 0)
    try:
        with zipfile.ZipFile(zip_path) as zf:
            zf.extractall(target)
    except zipfile.BadZipFile as exc:
        zip_path.unlink(missing_ok=True)
        raise InstallError("o arquivo do llama.cpp veio corrompido; rode a instalação de novo") from exc
    if not exe.exists():  # alguns zips trazem uma subpasta
        found = next(target.rglob("llama-server.exe"), None)
        if not found:
            raise InstallError("llama-server.exe não veio no pacote do llama.cpp")
        exe = found
    zip_path.unlink(missing_ok=True)
    return exe


def ensure_python_deps(progress: Progress) -> None:
    progress("Conferindo as dependências do Python (pip)", 0, 0, 0)
    r = subprocess.run([sys.executable, "-m", "pip", "install", "--disable-pip-version-check", "-q",
                        "-r", str(ROOT / "requirements.txt")], capture_output=True, text=True,
                       creationflags=0x08000000)
    if r.returncode != 0:
        raise InstallError("pip falhou: " + (r.stderr or r.stdout).strip()[-400:])


def write_settings(opt: ModelOption, exe: Path, model: Path, mmproj: Path) -> None:
    data = json.loads(SETTINGS_FILE.read_text(encoding="utf-8-sig")) if SETTINGS_FILE.exists() else {}
    srv = data.setdefault("server", {})
    srv.update({"autostart": True, "exe": portable_path(exe), "model": portable_path(model),
                "mmproj": portable_path(mmproj), "alias": opt.key, "mtp": opt.mtp})
    llm = data.setdefault("llm", {})
    llm.update({"model": "auto", "model_match": opt.key})
    tmp = SETTINGS_FILE.with_suffix(".tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    tmp.replace(SETTINGS_FILE)


def write_launcher(base: Path) -> None:
    """Atalho na pasta da area de trabalho. Reescrito a cada abertura do console,
    entao continua certo se a pasta do Shadowheart for copiada ou movida."""
    target = base / "Abrir Shadowheart.bat"
    text = (f'@echo off\r\nif not exist "{ROOT / "Shadowheart.bat"}" (\r\n'
            f'  echo A pasta do Shadowheart mudou de lugar. Abra o Shadowheart.bat dela uma vez.\r\n'
            f'  pause\r\n  exit /b 1\r\n)\r\ncall "{ROOT / "Shadowheart.bat"}" %*\r\n')
    if not target.exists() or target.read_text(encoding="utf-8", errors="replace") != text:
        target.write_text(text, encoding="utf-8", newline="")


def _pending_size(url: str, dest: Path) -> tuple[int, int]:
    """(tamanho total, ja baixado) de um download; (0, 0) se o arquivo ja esta completo."""
    if dest.exists():
        return 0, 0
    part = dest.with_name(dest.name + ".part")
    return remote_size(url), (part.stat().st_size if part.exists() else 0)


def install(opt: ModelOption, progress: InstallProgress, base: Path | None = None) -> Path:
    """Instala tudo e devolve a pasta da instalacao."""
    base = base or install_dir()
    base.mkdir(parents=True, exist_ok=True)
    model, mmproj = model_paths(opt, base)
    llama_zip = base / "downloads" / LLAMA_ZIP_URL.rsplit("/", 1)[1]
    model_url = HF.format(repo=opt.repo, path=opt.file)
    mmproj_url = HF.format(repo=opt.repo, path=opt.mmproj)

    overall = Overall(steps=6)
    progress("Calculando o tamanho dos downloads", 0, 0, 0, overall)
    files = [(LLAMA_ZIP_URL, llama_zip)] if not (base / "llama.cpp" / "llama-server.exe").exists() else []
    files += [(mmproj_url, mmproj), (model_url, model)]
    for url, dest in files:
        size, already = _pending_size(url, dest)
        overall.total += size
        overall.done += already
    offset = {"base": overall.done, "file_start": 0}

    def step(n: int) -> Progress:
        """Progresso de um arquivo, somado ao andamento geral."""
        overall.step = n
        offset["base"] = overall.done

        def cb(label: str, done: int, total: int, speed: float) -> None:
            if total and done <= total:
                if done < offset["file_start"]:  # primeira chamada de um download retomado
                    offset["file_start"] = 0
                overall.done = min(overall.total, offset["base"] + done - offset["file_start"])
            progress(label, done, total, speed, overall)
        return cb

    def file_step(n: int, dest: Path) -> Progress:
        part = dest.with_name(dest.name + ".part")
        cb = step(n)
        offset["file_start"] = part.stat().st_size if part.exists() and not dest.exists() else 0
        return cb

    ensure_python_deps(step(1))
    exe = install_llama(base, file_step(2, llama_zip))
    download(mmproj_url, mmproj, "Visão (mmproj)", file_step(3, mmproj))
    download(model_url, model, f"Modelo {opt.title}", file_step(4, model))
    overall.done = overall.total
    step(5)("Gravando o settings.json", 0, 0, 0)
    write_settings(opt, exe, model, mmproj)
    step(6)("Criando o atalho na pasta", 0, 0, 0)
    write_launcher(base)
    return base
