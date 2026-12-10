"""Processo em segundo plano do Shadowheart (roda sem janela, via pythonw).

- icone do ninja na bandeja (Abrir console / Capturar agora / Kill)
- atalho global (padrao Shift+Del) que dispara a captura
- fila de prints: cada print vai para a LLM, e a resposta vai para o log da sessao
"""
import argparse
import json
import os
import queue
import subprocess
import sys
import threading
import time
import tkinter as tk
import traceback
from datetime import datetime
from multiprocessing.connection import AuthenticationError, Listener
from pathlib import Path

import pystray
from PIL import Image

from . import APP_NAME, capture, llm, rentry, win
from .config import load_prompts, load_settings
from .logger import SessionLogger
from .paths import CAPTURES_DIR, ICON_PNG, ROOT, STATE_FILE, VENV_PYTHON
from .server import LocalServer

MUTEX_NAME = "Local\\ShadowheartDaemon"
KILL_EVENT_NAME = "Local\\ShadowheartKill"
MODE_LABEL = {"visible": "Visível", "incognito": "Incógnito"}
CREATE_NEW_CONSOLE = 0x00000010


class Daemon:
    def __init__(self, mode: str, log_path: Path):
        self.mode = mode
        self.log_path = Path(log_path)
        self.session = self.log_path.stem
        self.log: SessionLogger | None = None
        self.events: queue.Queue = queue.Queue()   # bandeja/atalho -> thread do Tk
        self.jobs: queue.Queue = queue.Queue()     # prints -> thread da IA
        self.print_count = 0
        self.selecting = False
        self.corners = capture.CornerSelector()
        self.conversation: dict | None = None  # conversa do print mais recente (para perguntas)
        self.model: str | None = None
        self.server: LocalServer | None = None
        self.ai_checked = threading.Event()  # verificacao inicial da IA terminou (com ou sem sucesso)
        self.stopping = False

    # ---------- inicio ----------
    def run(self) -> int:
        win.set_dpi_aware()
        self.instance = win.SingleInstance(MUTEX_NAME)
        if self.instance.already_running:
            return 3

        self.log = SessionLogger(self.log_path)
        self._install_excepthooks()
        settings = load_settings()
        self.hotkey_text = settings["hotkey_incognito"] if self.mode == "incognito" else settings["hotkey"]
        self.shift_tap_max_ms = settings.get("shift_tap_max_ms", 400)
        self.hotkey_label = ("SHIFT (toque)" if self.hotkey_text.strip().lower() == "shift"
                             else self.hotkey_text.upper())
        self.log.info(f"Sessão iniciada em modo {MODE_LABEL[self.mode]} (PID {os.getpid()}).")
        self._start_ipc()
        self._write_state()

        self.root = tk.Tk()
        self.root.withdraw()
        self.root.report_callback_exception = self._tk_exception

        threading.Thread(target=self._worker, name="llm-worker", daemon=True).start()
        threading.Thread(target=self._wait_kill_signal, name="kill-signal", daemon=True).start()
        self._start_tray()
        self._start_hotkey()
        threading.Thread(target=self._startup_checks, args=(settings,), name="startup", daemon=True).start()

        self.root.after(50, self._pump)
        self.root.mainloop()
        return 0

    def _write_state(self) -> None:
        STATE_FILE.write_text(json.dumps({
            "pid": os.getpid(), "mode": self.mode, "log": str(self.log_path),
            "session": self.session, "hotkey": self.hotkey_label,
            "started": datetime.now().isoformat(timespec="seconds"),
            "ipc_port": self.ipc_port, "ipc_key": self.ipc_key.hex(),
        }, ensure_ascii=False, indent=2), encoding="utf-8")

    # ---------- perguntas vindas do console ----------
    def _start_ipc(self) -> None:
        """Canal local (127.0.0.1 + chave aleatoria) para o console mandar perguntas sobre o print."""
        self.ipc_key = os.urandom(16)
        self.listener = Listener(("127.0.0.1", 0), authkey=self.ipc_key)
        self.ipc_port = self.listener.address[1]
        threading.Thread(target=self._ipc_loop, name="ipc", daemon=True).start()

    def _ipc_loop(self) -> None:
        while not self.stopping:
            try:
                conn = self.listener.accept()
            except (AuthenticationError, OSError, EOFError):
                continue
            try:
                with conn:
                    msg = conn.recv()
                    conn.send(self._on_ipc(msg))
            except (OSError, EOFError, ValueError):
                pass

    def _on_ipc(self, msg: dict) -> dict:
        if not isinstance(msg, dict) or msg.get("type") != "followup":
            return {"ok": False, "error": "mensagem desconhecida"}
        question = str(msg.get("question", "")).strip()
        n = int(msg.get("print", 0))
        if not question:
            return {"ok": False, "error": "pergunta vazia"}
        if n != self.print_count:
            return {"ok": False, "error": f"o print {n} já foi substituído pelo print {self.print_count}"}
        self.log.info(f"Pergunta sobre o print {n}: {question}")
        self.jobs.put(("followup", n, question))
        return {"ok": True}

    def _start_tray(self) -> None:
        icon_img = Image.open(ICON_PNG)
        menu = pystray.Menu(
            pystray.MenuItem(f"{APP_NAME} — modo {MODE_LABEL[self.mode]}", lambda: None, enabled=False),
            pystray.MenuItem("Abrir console", lambda: self.events.put("console"), default=True),
            pystray.MenuItem("Capturar agora", lambda: self.events.put("capture")),
            pystray.Menu.SEPARATOR,
            pystray.MenuItem("Kill", lambda: self.events.put("kill")),
        )
        self.tray = pystray.Icon("shadowheart", icon_img, f"{APP_NAME} ({MODE_LABEL[self.mode]})", menu)
        self.tray.run_detached()
        self.log.info("Ícone do ninja adicionado à bandeja do sistema.")

    def _start_hotkey(self) -> None:
        on_press = lambda: self.events.put("capture")  # noqa: E731
        on_error = lambda msg: self.log.error(msg)  # noqa: E731
        if self.hotkey_text.strip().lower() == "shift":
            self.hotkey = win.ShiftTapListener(on_press, on_error, int(self.shift_tap_max_ms))
            how = "Toque no SHIFT sozinho (apertar e soltar rápido) para marcar cada canto"
        else:
            self.hotkey = win.HotkeyListener(self.hotkey_text, on_press, on_error)
            how = f"Pressione {self.hotkey_text.upper()} para tirar um print"
        self.hotkey.start()
        self.hotkey.ready.wait(5)
        if self.hotkey.ok:
            self.log.info(f"Atalho {self.hotkey_label} registrado. {how}.")

    def _llm_cfg(self, settings: dict) -> dict:
        """Com o servidor proprio ligado, o endereco da IA e sempre o dele."""
        cfg = dict(settings["llm"])
        if self.server:
            cfg["base_url"] = self.server.base_url
        return cfg

    def _startup_checks(self, settings: dict) -> None:
        srv = settings["server"]
        if srv.get("autostart"):
            self.server = LocalServer(srv, self.log, self.session)
            if not self.server.start():
                self.log.warning("Os prints serão tirados, mas não terão resposta enquanto o servidor estiver fora.")
                self.ai_checked.set()  # libera a fila: sem isso os prints esperariam para sempre
                return
        cfg = self._llm_cfg(settings)
        try:
            self.model = llm.resolve_model(cfg)
            self.log.info(f"IA pronta para responder em {cfg['base_url']} — modelo: {self.model}")
        except llm.LLMError as exc:
            self.log.error(f"Servidor de IA indisponível: {exc}")
            self.log.warning("Os prints serão tirados, mas só terão resposta quando o servidor estiver no ar.")
        finally:
            self.ai_checked.set()

    # ---------- eventos (thread do Tk) ----------
    def _pump(self) -> None:
        try:
            while True:
                event = self.events.get_nowait()
                if event == "capture":
                    self._on_capture()
                elif event == "console":
                    self._open_console()
                elif event == "kill":
                    self._kill()
                    return
        except queue.Empty:
            pass
        self.root.after(50, self._pump)

    def _on_capture(self) -> None:
        if self.mode == "visible":
            if self.selecting:
                return
            self.selecting = True
            capture.SelectionOverlay(self.root, self._on_region_selected)
        else:
            cap = load_settings()["capture"]
            if cap["incognito_region"] == "corners":
                self._on_corner(float(cap.get("corner_timeout_seconds", 20)))
            else:
                region, desc = capture.incognito_region(cap["incognito_region"])
                self._take(region, desc)

    def _on_corner(self, timeout: float) -> None:
        """Modo incognito: cada atalho marca um canto na posicao do mouse, sem desenhar nada."""
        again = ("toque no SHIFT de novo" if self.hotkey_text.strip().lower() == "shift"
                 else f"aperte {self.hotkey_label} de novo")
        result, data = self.corners.press(win.cursor_pos(), time.monotonic(), timeout)
        if result == "first":
            self.log.info(f"Canto 1 marcado em {data}. Leve o mouse ao canto oposto e {again} "
                          f"(expira em {timeout:.0f}s).")
        elif result == "expired":
            self.log.warning(f"O canto anterior expirou. Novo canto 1 marcado em {data}.")
        elif result == "small":
            self.log.warning(f"Área de {data[2]}x{data[3]} px pequena demais; seleção descartada. "
                             f"Comece de novo pelo canto 1.")
        else:
            capture.save_last_region(data)
            x, y, w, h = data
            self._take(data, f"área marcada pelos cantos ({x}, {y}) a ({x + w}, {y + h})")

    def _on_region_selected(self, region) -> None:
        self.selecting = False
        if region is None:
            self.log.warning("Seleção cancelada; nenhum print foi tirado.")
            return
        capture.save_last_region(region)
        self._take(region, "área selecionada")

    def _take(self, region, desc: str) -> None:
        try:
            img = capture.grab(region)
        except Exception as exc:  # noqa: BLE001 - qualquer falha de captura vai para o log
            self.log.error(f"Falha ao capturar a tela: {exc}")
            return
        self.print_count += 1
        n = self.print_count
        self.log.info(f"O print {n} foi tirado às {datetime.now():%H:%M:%S} "
                      f"({desc}, {img.width}x{img.height} px).")
        pending = self.jobs.qsize()
        if pending:
            self.log.warning(f"Print {n} na fila: {pending} print(s) ainda aguardando a IA.")
        self.jobs.put(("print", n, img))

    def _open_console(self) -> None:
        try:
            subprocess.Popen([str(VENV_PYTHON), "-m", "shadowheart.console", "--attach"],
                             cwd=ROOT, creationflags=CREATE_NEW_CONSOLE)
        except OSError as exc:
            self.log.error(f"Não foi possível abrir o console: {exc}")

    # ---------- IA (thread propria) ----------
    def _worker(self) -> None:
        while True:
            kind, n, data = self.jobs.get()
            if self.stopping:
                return
            try:
                if kind == "print":
                    self._process(n, data)
                else:
                    self._followup(n, data)
            except Exception:  # noqa: BLE001
                self.log.error(f"Erro inesperado ao processar o print {n}.", traceback.format_exc())

    def _ensure_ai(self, what: str) -> dict | None:
        """Espera a IA ficar pronta; devolve a config da IA ou None se ela estiver fora."""
        if not self.ai_checked.is_set():
            self.log.info(f"{what} aguardando o servidor de IA terminar de carregar...")
            self.ai_checked.wait()
        if self.server and not self.server.ready.is_set():
            self.log.error(f"{what} sem resposta: o servidor de IA não está no ar.")
            return None
        cfg = self._llm_cfg(load_settings())
        if not self.model or cfg.get("model", "auto") != "auto":
            self.model = llm.resolve_model(cfg)
        return cfg

    def _followup(self, n: int, question: str) -> None:
        """Pergunta de acompanhamento: manda o print + toda a conversa dele + a pergunta nova."""
        if n != self.print_count:
            self.log.warning(f"A pergunta sobre o print {n} foi descartada: o print {self.print_count} "
                             "já foi tirado e a conversa agora é sobre ele.")
            return
        conv = self.conversation
        if not conv or conv["print"] != n:
            self.log.warning(f"O print {n} ainda não tem resposta; não dá para perguntar sobre ele.")
            return
        try:
            prompts = load_prompts()
        except (OSError, ValueError) as exc:
            self.log.error(f"prompts.json inválido: {exc}")
            return
        try:
            cfg = self._ensure_ai(f"A pergunta sobre o print {n}")
            if cfg is None:
                return
            messages = conv["messages"] + [llm.followup_message(prompts, question)]
            t0 = time.perf_counter()
            answer, usage = llm.chat(cfg, messages, self.model)
        except llm.LLMError as exc:
            self.model = None
            self.log.error(f"A IA não respondeu à pergunta sobre o print {n}: {exc}")
            return
        if self.conversation is not conv or n != self.print_count:  # chegou um print novo no meio
            self.log.warning(f"Resposta sobre o print {n} descartada: um print novo foi tirado enquanto ela era gerada.")
            return
        conv["messages"] = messages + [{"role": "assistant", "content": answer}]
        conv["turns"] += 1
        tokens = usage.get("completion_tokens")
        extra = f", {tokens} tokens" if tokens else ""
        self.log.info(f"Resposta à pergunta {conv['turns']} sobre o print {n} "
                      f"({time.perf_counter() - t0:.1f}s{extra}):", answer)
        if self.server and (stats := self.server.last_stats()):
            self.log.info(f"Desempenho: {stats}")
        self._publish(n, answer, pergunta=question)

    def _process(self, n: int, img: Image.Image) -> None:
        settings = load_settings()
        cap = settings["capture"]
        if cap.get("save_captures", True):
            folder = CAPTURES_DIR / self.session
            folder.mkdir(parents=True, exist_ok=True)
            path = folder / f"print_{n:03d}.png"
            img.save(path)
            self.log.info(f"Print {n} salvo em {path.relative_to(ROOT)}.")
        try:
            prompts = load_prompts()
        except (OSError, ValueError) as exc:
            self.log.error(f"O print {n} sem resposta: prompts.json inválido: {exc}")
            return

        try:
            cfg = self._ensure_ai(f"O print {n}")
            if cfg is None:
                return
            self.log.info(f"Enviando o print {n} ao modelo {self.model}...")
            messages = llm.initial_messages(prompts, img, int(cap.get("max_image_side", 1600)))
            t0 = time.perf_counter()
            answer, usage = llm.chat(cfg, messages, self.model)
        except llm.LLMError as exc:
            self.model = None
            self.log.error(f"A IA não respondeu ao print {n}: {exc}")
            return
        secs = time.perf_counter() - t0
        tokens = usage.get("completion_tokens")
        extra = f", {tokens} tokens" if tokens else ""
        if n == self.print_count:  # so o print mais recente abre conversa
            self.conversation = {"print": n, "turns": 0,
                                 "messages": messages + [{"role": "assistant", "content": answer}]}
        self.log.info(f"Resposta do print {n} ({secs:.1f}s{extra}):", answer)
        if self.server and (stats := self.server.last_stats()):
            self.log.info(f"Desempenho do print {n}: {stats}")
        self._publish(n, answer)

    def _publish(self, n: int, answer: str, pergunta: str | None = None) -> None:
        """Manda a resposta para o rentry.co. Falha aqui nunca derruba a sessao."""
        cfg = load_settings().get("rentry") or {}
        if not cfg.get("enabled"):
            return
        stamp = datetime.now().strftime("%d/%m %H:%M")
        lines = [f"![{APP_NAME}]({cfg['header_image']})", ""] if cfg.get("header_image") else []
        lines += [f"# {APP_NAME} — print {n}", "", f"*Sessão `{self.session}` · {stamp}*"]
        if pergunta:
            lines += ["", f"**Pergunta:** {pergunta}"]
        lines += ["", answer]
        try:
            url = rentry.publish(cfg, "\n".join(lines))
        except rentry.RentryError as exc:
            self.log.warning(f"rentry.co não publicou a resposta do print {n}: {exc}")
            return
        except (OSError, ValueError) as exc:
            self.log.warning(f"rentry.co falhou ao publicar o print {n}: {exc}")
            return
        self.log.info(f"Publicado no rentry.co: {url}")

    # ---------- encerramento ----------
    def _wait_kill_signal(self) -> None:
        win.NamedEvent(KILL_EVENT_NAME).wait()
        self.kill_source = "pelo comando --kill"
        self.events.put("kill")

    def _kill(self) -> None:
        self.stopping = True
        self.log.info(f"Kill acionado {getattr(self, 'kill_source', 'pela bandeja')}. Encerrando a sessão.")
        try:
            self.hotkey.stop()
        except Exception:  # noqa: BLE001
            pass
        if self.server:
            self.server.stop()
        try:
            self.tray.stop()
        except Exception:  # noqa: BLE001
            pass
        try:
            STATE_FILE.unlink(missing_ok=True)
        except OSError:
            pass
        self.log.info(f"Sessão encerrada. {self.print_count} print(s) nesta sessão.")
        self.log.close()
        self.root.destroy()

    def _install_excepthooks(self) -> None:
        def hook(exc_type, exc, tb):
            self.log.error(f"Erro não tratado: {exc}", "".join(traceback.format_exception(exc_type, exc, tb)))
        sys.excepthook = hook
        threading.excepthook = lambda args: hook(args.exc_type, args.exc_value, args.exc_traceback)

    def _tk_exception(self, exc_type, exc, tb) -> None:
        self.selecting = False
        self.log.error(f"Erro na interface: {exc}", "".join(traceback.format_exception(exc_type, exc, tb)))


def main() -> None:
    parser = argparse.ArgumentParser(description="Processo em segundo plano do Shadowheart")
    parser.add_argument("--mode", choices=("visible", "incognito"), required=True)
    parser.add_argument("--log", required=True)
    args = parser.parse_args()
    code = Daemon(args.mode, Path(args.log)).run()
    os._exit(code)  # encerra tambem as threads de fundo


if __name__ == "__main__":
    main()
