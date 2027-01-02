"""Start and supervise the local backend and, in development, Vite."""

import argparse
import ctypes
import json
import logging
import os
import shutil
import signal
import subprocess
import sys
import webbrowser
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from threading import Event
from time import monotonic
from urllib.error import URLError
from urllib.request import ProxyHandler, build_opener

from quizforge.config import PROJECT_ROOT, Settings, load_settings
from quizforge import __version__
from quizforge.persistence.database import engine
from quizforge.persistence.models import verify_application_schema

logger = logging.getLogger(__name__)
_FRONTEND = PROJECT_ROOT / "frontend"
_VITE = _FRONTEND / "node_modules" / "vite" / "bin" / "vite.js"
_POLL_INTERVAL = 0.2
_SHUTDOWN_GRACE = 3


@contextmanager
def _handle_console_close(stop: Event, stopped: Event) -> Iterator[None]:
    if sys.platform != "win32":
        yield
        return

    handler_type = ctypes.WINFUNCTYPE(ctypes.c_int, ctypes.c_uint)

    @handler_type
    def handler(event: int) -> int:
        if event in (0, 1, 2):  # Ctrl+C, Ctrl+Break, window close
            stop.set()
            if event == 2:
                stopped.wait(_SHUTDOWN_GRACE + 1)
            return 1
        return 0

    set_handler = ctypes.windll.kernel32.SetConsoleCtrlHandler
    registered = set_handler(handler, True)
    try:
        yield
    finally:
        stopped.set()
        if registered:
            set_handler(handler, False)


def _browser_origin(settings: Settings) -> str:
    host = {"0.0.0.0": "127.0.0.1", "::": "::1"}.get(settings.app_host, settings.app_host)
    if ":" in host:
        host = f"[{host}]"
    return f"http://{host}:{settings.app_port}"


def _run_child(
    argv: list[str], cwd: Path, env: dict[str, str],
) -> subprocess.Popen[bytes]:
    flags = subprocess.CREATE_NEW_PROCESS_GROUP if sys.platform == "win32" else 0
    return subprocess.Popen(argv, cwd=cwd, env=env, creationflags=flags)


def _stop_children(children: list[subprocess.Popen[bytes]]) -> None:
    running = [child for child in reversed(children) if child.poll() is None]
    for child in running:
        try:
            child.send_signal(signal.CTRL_BREAK_EVENT if sys.platform == "win32" else signal.SIGINT)
        except OSError:
            continue
    deadline = monotonic() + _SHUTDOWN_GRACE
    for child in running:
        try:
            child.wait(timeout=max(0, deadline - monotonic()))
        except subprocess.TimeoutExpired:
            if sys.platform == "win32":
                subprocess.run(
                    ["taskkill.exe", "/PID", str(child.pid), "/T", "/F"],
                    check=False, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                )
            else:
                child.kill()
            child.wait()


def _wait_for_health(
    origin: str, backend: subprocess.Popen[bytes], timeout: float, stop: Event,
) -> bool:
    deadline = monotonic() + timeout
    opener = build_opener(ProxyHandler({}))
    while not stop.wait(_POLL_INTERVAL):
        if backend.poll() is not None:
            raise RuntimeError("后端启动失败，请检查上方日志和端口设置。")
        remaining = deadline - monotonic()
        if remaining <= 0:
            raise RuntimeError("等待 /health 超时，请检查后端日志。")
        try:
            with opener.open(f"{origin}/health", timeout=min(1, remaining)) as response:
                payload = json.load(response)
                if payload == {"status": "ok", "version": __version__, "db": "ok"}:
                    return True
        except (URLError, OSError, ValueError):
            continue
    return False


def _prepare_frontend(dev: bool, settings: Settings, env: dict[str, str]) -> None:
    if not dev and (settings.frontend_dist_path / "index.html").is_file():
        return
    npm = shutil.which("npm.cmd" if sys.platform == "win32" else "npm")
    if npm is None:
        raise RuntimeError("构建或运行前端需要在 PATH 中安装 Node.js 和 npm。")
    if not _VITE.is_file():
        subprocess.run([npm, "ci"], cwd=_FRONTEND, env=env, check=True)
    if not dev:
        subprocess.run([npm, "run", "build"], cwd=_FRONTEND, env=env, check=True)
        if not (settings.frontend_dist_path / "index.html").is_file():
            raise RuntimeError("前端构建未生成配置目录中的 index.html。")


def _launch(dev: bool, settings: Settings) -> None:
    if not settings.data_dir.is_dir():
        raise RuntimeError("数据目录不存在。请确认配置后在 backend 目录运行 python -m quizforge.init_db")
    verify_application_schema(engine)
    origin = _browser_origin(settings)
    child_env = {
        **os.environ,
        "QUIZFORGE_API_ORIGIN": origin,
        "QUIZFORGE_FRONTEND_OUT_DIR": str(settings.frontend_dist_path),
    }
    backend_args = [
        sys.executable, "-m", "uvicorn", "quizforge.main:app",
        "--host", settings.app_host, "--port", str(settings.app_port),
    ]
    backend_args += ["--reload"] if dev else ["--workers", "1"]
    stop, stopped = Event(), Event()
    children: list[subprocess.Popen[bytes]] = []
    with _handle_console_close(stop, stopped):
        try:
            _prepare_frontend(dev, settings, child_env)
            if stop.is_set():
                return
            backend = _run_child(backend_args, PROJECT_ROOT / "backend", child_env)
            children.append(backend)
            if not _wait_for_health(origin, backend, settings.startup_timeout_seconds, stop):
                return
            if dev:
                children.append(_run_child(
                    ["node", str(_VITE), "--strictPort", "--open"], _FRONTEND, child_env,
                ))
            else:
                logger.info("QuizForge 已启动：%s", origin)
                webbrowser.open(origin)
            while not stop.wait(_POLL_INTERVAL):
                if any(child.poll() is not None for child in children):
                    raise RuntimeError("QuizForge 服务已退出，请检查上方日志。")
        except KeyboardInterrupt:
            pass
        finally:
            _stop_children(children)


def main() -> int:
    parser = argparse.ArgumentParser(description="启动本地 QuizForge")
    parser.add_argument("--dev", action="store_true")
    args = parser.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(message)s")
    try:
        _launch(args.dev, load_settings())
    except (OSError, RuntimeError, subprocess.CalledProcessError) as error:
        logger.error("%s", error)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
