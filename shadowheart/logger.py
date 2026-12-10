"""Log da sessao: uma linha por evento, no formato [Nivel] [HH:MM:SS] mensagem.

O arquivo e a fonte de verdade: o console so le e mostra o que esta aqui.
"""
import threading
from datetime import datetime
from pathlib import Path

from .paths import LOGS_DIR

LEVELS = ("Info", "Warning", "Error")
CONTINUATION = "    "  # linhas extras de um mesmo evento (ex.: a resposta da IA)


def session_name(now: datetime | None = None) -> str:
    now = now or datetime.now()
    return now.strftime("Sessao_%d_%m_%Y_%H_%M_Log_de_execucao")


def new_log_path(now: datetime | None = None) -> Path:
    base = session_name(now)
    path = LOGS_DIR / f"{base}.txt"
    n = 2
    while path.exists():  # duas sessoes no mesmo minuto
        path = LOGS_DIR / f"{base}_{n}.txt"
        n += 1
    return path


class SessionLogger:
    def __init__(self, path: Path):
        self.path = Path(path)
        self._lock = threading.Lock()
        self._fh = open(self.path, "a", encoding="utf-8", newline="\n")

    def _write(self, level: str, message: str, details: str | None = None) -> None:
        stamp = datetime.now().strftime("%H:%M:%S")
        lines = [f"[{level}] [{stamp}] {message}"]
        if details:
            lines += [CONTINUATION + ln for ln in details.rstrip().splitlines()]
        with self._lock:
            if self._fh.closed:  # sessao ja encerrada (Kill)
                return
            self._fh.write("\n".join(lines) + "\n")
            self._fh.flush()

    def info(self, message: str, details: str | None = None) -> None:
        self._write("Info", message, details)

    def warning(self, message: str, details: str | None = None) -> None:
        self._write("Warning", message, details)

    def error(self, message: str, details: str | None = None) -> None:
        self._write("Error", message, details)

    def close(self) -> None:
        with self._lock:
            self._fh.close()
