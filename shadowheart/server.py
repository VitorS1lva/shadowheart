"""Servidor de IA local (llama.cpp llama-server), iniciado e encerrado junto com a sessao.

Roda sem janela. A saida do llama-server vai para logs/<sessao>_llama-server.txt;
os eventos importantes (inicio, pronto, velocidade, queda, encerramento) vao para o log da sessao.
"""
import ctypes
import re
import subprocess
import threading
import time
from ctypes import wintypes
from pathlib import Path

from . import llm
from .logger import SessionLogger
from .paths import LOGS_DIR, ROOT, resolve_path

CREATE_NO_WINDOW = 0x08000000
SPEED_RE = re.compile(r"\beval time =\s*([\d.]+) ms /\s*(\d+) tokens .*?([\d.]+) tokens per second")
PROMPT_RE = re.compile(r"prompt eval time =\s*([\d.]+) ms /\s*(\d+) tokens")
ACCEPT_RE = re.compile(r"draft acceptance = ([\d.]+)")


def _resolve(path: str) -> Path:
    return resolve_path(path)


class _KillOnCloseJob:
    """Job object do Windows: se o Shadowheart morrer de qualquer jeito, o llama-server morre junto
    (nao fica ocupando a VRAM sozinho)."""

    def __init__(self):
        k32 = ctypes.WinDLL("kernel32", use_last_error=True)
        k32.CreateJobObjectW.restype = wintypes.HANDLE
        k32.OpenProcess.restype = wintypes.HANDLE
        self.k32 = k32
        self.handle = k32.CreateJobObjectW(None, None)

        class LIMIT(ctypes.Structure):
            _fields_ = [("PerProcessUserTimeLimit", ctypes.c_int64), ("PerJobUserTimeLimit", ctypes.c_int64),
                        ("LimitFlags", wintypes.DWORD), ("MinimumWorkingSetSize", ctypes.c_size_t),
                        ("MaximumWorkingSetSize", ctypes.c_size_t), ("ActiveProcessLimit", wintypes.DWORD),
                        ("Affinity", ctypes.c_size_t), ("PriorityClass", wintypes.DWORD),
                        ("SchedulingClass", wintypes.DWORD)]

        class IO(ctypes.Structure):
            _fields_ = [(n, ctypes.c_uint64) for n in ("r", "w", "o", "rb", "wb", "ob")]

        class EXT(ctypes.Structure):
            _fields_ = [("Basic", LIMIT), ("Io", IO), ("ProcessMemoryLimit", ctypes.c_size_t),
                        ("JobMemoryLimit", ctypes.c_size_t), ("PeakProcessMemoryUsed", ctypes.c_size_t),
                        ("PeakJobMemoryUsed", ctypes.c_size_t)]

        info = EXT()
        info.Basic.LimitFlags = 0x2000  # JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE
        k32.SetInformationJobObject(self.handle, 9, ctypes.byref(info), ctypes.sizeof(info))

    def add(self, pid: int) -> bool:
        h = self.k32.OpenProcess(0x0001 | 0x0100, False, pid)  # PROCESS_TERMINATE | SET_QUOTA
        if not h:
            return False
        try:
            return bool(self.k32.AssignProcessToJobObject(self.handle, h))
        finally:
            self.k32.CloseHandle(h)


class LocalServer:
    def __init__(self, cfg: dict, log: SessionLogger, session: str):
        self.cfg = cfg
        self.log = log
        self.exe = _resolve(cfg["exe"])
        self.model = _resolve(cfg["model"])
        self.mmproj = _resolve(cfg["mmproj"]) if cfg.get("mmproj") else None
        self.base_url = f"http://{cfg.get('host', '127.0.0.1')}:{int(cfg.get('port', 8080))}/v1"
        self.server_log = LOGS_DIR / f"{session}_llama-server.txt"
        self.proc: subprocess.Popen | None = None
        self.ready = threading.Event()
        self.stopping = False
        self._log_pos = 0

    # ----- comando -----
    def command(self) -> list[str]:
        c = self.cfg
        cmd = [str(self.exe), "-m", str(self.model)]
        if self.mmproj:
            cmd += ["--mmproj", str(self.mmproj)]
        cmd += ["-a", c.get("alias", "local-model"),
                "--host", c.get("host", "127.0.0.1"), "--port", str(c.get("port", 8080)),
                "-ngl", str(c.get("gpu_layers", 999)), "-c", str(c.get("context", 16384)),
                "-np", "1", "-fa", "on", "--no-webui", "--log-file", str(self.server_log)]
        if c.get("kv_cache_type"):
            cmd += ["-ctk", c["kv_cache_type"], "-ctv", c["kv_cache_type"]]
        if c.get("mtp"):
            cmd += ["--spec-type", "draft-mtp"]
        return cmd + [str(a) for a in c.get("extra_args", [])]

    def version(self) -> str:
        try:
            r = subprocess.run([str(self.exe), "--version"], capture_output=True, text=True, timeout=15,
                               creationflags=CREATE_NO_WINDOW)
            m = re.search(r"build (\d+)", r.stdout + r.stderr)
            return f"build {m.group(1)}" if m else "versão desconhecida"
        except (OSError, subprocess.SubprocessError):
            return "versão desconhecida"

    # ----- ciclo de vida -----
    def start(self) -> bool:
        for label, path in (("llama-server.exe", self.exe), ("modelo", self.model), ("mmproj", self.mmproj)):
            if path is not None and not path.exists():
                self.log.error(f"Servidor de IA: {label} não encontrado em {path}")
                return False

        try:  # ja tem alguem respondendo nessa porta?
            llm.list_models({"base_url": self.base_url})
            self.log.warning(f"Já existe um servidor de IA em {self.base_url}; usando ele em vez de iniciar outro.")
            self.ready.set()
            return True
        except llm.LLMError:
            pass

        c = self.cfg
        self.log.info(
            f"Iniciando o servidor de IA llama.cpp ({self.version()}, Vulkan) em segundo plano, sem janela.",
            f"Modelo: {self.model.name}\n"
            f"Visão (mmproj): {self.mmproj.name if self.mmproj else 'desligada'}\n"
            f"GPU: {c.get('gpu_layers', 999)} camadas | Contexto: {c.get('context', 16384)} tokens | "
            f"Cache KV: {c.get('kv_cache_type') or 'padrão'} | MTP: {'ligado' if c.get('mtp') else 'desligado'}\n"
            f"Endereço: {self.base_url}\n"
            f"Log do servidor: logs\\{self.server_log.name}",
        )
        t0 = time.perf_counter()
        try:
            self.proc = subprocess.Popen(self.command(), cwd=self.exe.parent, creationflags=CREATE_NO_WINDOW,
                                         stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                                         stderr=subprocess.DEVNULL)
        except OSError as exc:
            self.log.error(f"Não foi possível iniciar o llama-server: {exc}")
            return False
        try:
            self.job = _KillOnCloseJob()
            self.job.add(self.proc.pid)
        except OSError:
            pass
        self.log.info(f"llama-server iniciado (PID {self.proc.pid}). Carregando o modelo na GPU...")

        deadline = time.time() + float(c.get("ready_timeout_seconds", 180))
        while time.time() < deadline:
            if self.proc.poll() is not None:
                self.log.error(f"O llama-server fechou durante o carregamento (código {self.proc.returncode}).",
                               self.tail())
                return False
            try:
                llm.list_models({"base_url": self.base_url})
                break
            except llm.LLMError:
                time.sleep(1)
        else:
            self.log.error("O servidor de IA não ficou pronto a tempo.", self.tail())
            return False

        self._log_pos = self.server_log.stat().st_size if self.server_log.exists() else 0
        self.log.info(f"Servidor de IA pronto em {time.perf_counter() - t0:.1f}s.")
        self.ready.set()
        threading.Thread(target=self._watch, name="server-watch", daemon=True).start()
        return True

    def _watch(self) -> None:
        code = self.proc.wait()
        if not self.stopping:
            self.ready.clear()
            self.log.error(f"O servidor de IA parou inesperadamente (código {code}). "
                           "Os próximos prints não terão resposta.", self.tail())

    def stop(self) -> None:
        self.stopping = True
        if not self.proc or self.proc.poll() is not None:
            return
        self.log.info(f"Encerrando o servidor de IA (PID {self.proc.pid}) e liberando a VRAM...")
        self.proc.terminate()
        try:
            self.proc.wait(10)
        except subprocess.TimeoutExpired:
            self.proc.kill()
        self.log.info("Servidor de IA encerrado.")

    # ----- leitura do log do servidor -----
    def tail(self, n: int = 12) -> str:
        try:
            lines = self.server_log.read_text(encoding="utf-8", errors="replace").splitlines()
        except OSError:
            return "(sem log do servidor)"
        return "\n".join(lines[-n:]) or "(log do servidor vazio)"

    def last_stats(self) -> str | None:
        """Velocidade da ultima resposta, lida do log do llama-server."""
        try:
            with open(self.server_log, encoding="utf-8", errors="replace") as fh:
                fh.seek(self._log_pos)
                chunk = fh.read()
                self._log_pos = fh.tell()
        except OSError:
            return None
        parts = []
        if m := list(PROMPT_RE.finditer(chunk)):
            parts.append(f"leitura do print: {float(m[-1].group(1)) / 1000:.1f}s ({m[-1].group(2)} tokens)")
        if m := list(SPEED_RE.finditer(chunk)):
            parts.append(f"geração: {float(m[-1].group(3)):.1f} tokens/s")
        if m := list(ACCEPT_RE.finditer(chunk)):
            parts.append(f"MTP aceitou {float(m[-1].group(1)) * 100:.0f}% dos tokens antecipados")
        return " | ".join(parts) or None
