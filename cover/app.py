"""COVER desktop-style app mode.

The local COVER UI is a loopback HTTP server (no external network). This module
opens it in a standalone Chromium/Edge **app window** (no tabs/address bar) with
an isolated browser profile, so it behaves like a desktop app rather than a
website. If ``pywebview`` is installed (optional extra ``.[desktop]``), a native
webview window is used when no Chromium-based app browser is available. Only as
a last resort is the system default browser opened.
"""
from __future__ import annotations

import os
import shutil
import subprocess
import sys
import threading
import time
import webbrowser
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable

from .paths import verified_pack_path
from .policies import import_policy_pack
from .store import Store
from .util import harden_private_dir
from .web import CoverHTTPServer, make_server

APP_NAME = "COVER"
APP_WIDTH = 1280
APP_HEIGHT = 860
APP_MIN_WIDTH = 960
APP_MIN_HEIGHT = 640


class AppError(RuntimeError):
    pass


@dataclass
class AppServer:
    server: CoverHTTPServer
    thread: threading.Thread
    url: str

    @property
    def port(self) -> int:
        return int(self.server.server_address[1])

    def stop(self) -> None:
        try:
            self.server.shutdown()
        except Exception:  # noqa: BLE001
            pass
        try:
            self.server.server_close()
        except Exception:  # noqa: BLE001
            pass
        try:
            self.thread.join(timeout=5)
        except Exception:  # noqa: BLE001
            pass


def _ensure_app_db(db_path: str) -> None:
    """Create/open the local DB; initialize an empty DB with the verified pack."""
    store = Store(str(db_path))
    try:
        if not store.scalar("SELECT COUNT(*) FROM policy_versions"):
            import_policy_pack(store, str(verified_pack_path()), actor="app-init")
    finally:
        store.close()


def start_app_server(db_path: str = "cover.db", *, port: int = 8765) -> AppServer:
    """Start the loopback-only COVER server for the app window (never binds externally)."""
    _ensure_app_db(db_path)
    try:
        srv = make_server(str(db_path), host="127.0.0.1", port=int(port))
    except OSError:
        if int(port) == 0:
            raise
        # Requested port is busy: pick a free loopback port rather than failing/lagging.
        srv = make_server(str(db_path), host="127.0.0.1", port=0)
    thread = threading.Thread(target=srv.serve_forever, daemon=True, name="cover-app-server")
    thread.start()
    url = f"http://127.0.0.1:{int(srv.server_address[1])}/"
    return AppServer(server=srv, thread=thread, url=url)


def app_profile_dir() -> Path:
    env = os.environ.get("COVER_APP_PROFILE_DIR")
    if env:
        return Path(env)
    if os.name == "nt":
        base = os.environ.get("LOCALAPPDATA") or str(Path.home() / "AppData" / "Local")
        return Path(base) / "COVER" / "app-profile"
    if sys.platform == "darwin":
        return Path.home() / "Library" / "Application Support" / "COVER" / "app-profile"
    base = os.environ.get("XDG_DATA_HOME") or str(Path.home() / ".local" / "share")
    return Path(base) / "cover" / "app-profile"


def find_app_browser() -> str | None:
    """Locate a Chromium-based browser that supports ``--app=`` standalone windows."""
    env = os.environ.get("COVER_APP_BROWSER")
    if env and Path(env).is_file():
        return str(Path(env))
    if os.name == "nt":
        roots = [
            os.environ.get("PROGRAMFILES(X86)"),
            os.environ.get("PROGRAMFILES"),
            os.environ.get("LOCALAPPDATA"),
        ]
        rels = [
            r"Microsoft\Edge\Application\msedge.exe",
            r"Google\Chrome\Application\chrome.exe",
            r"BraveSoftware\Brave-Browser\Application\brave.exe",
            r"Chromium\Application\chrome.exe",
        ]
        for root in roots:
            if not root:
                continue
            for rel in rels:
                candidate = Path(root) / rel
                if candidate.is_file():
                    return str(candidate)
    if sys.platform == "darwin":
        for candidate in (
            "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
            "/Applications/Microsoft Edge.app/Contents/MacOS/Microsoft Edge",
            "/Applications/Brave Browser.app/Contents/MacOS/Brave Browser",
            "/Applications/Chromium.app/Contents/MacOS/Chromium",
        ):
            if Path(candidate).is_file():
                return candidate
    for name in ("google-chrome", "google-chrome-stable", "chromium", "chromium-browser", "microsoft-edge", "microsoft-edge-stable", "brave-browser"):
        found = shutil.which(name)
        if found:
            return found
    return None


def build_app_window_command(
    url: str,
    browser_path: str,
    profile_dir: str | os.PathLike[str],
    *,
    width: int = APP_WIDTH,
    height: int = APP_HEIGHT,
) -> list[str]:
    """Build the Chromium/Edge standalone-app-window command (no tabs/address bar)."""
    return [
        str(browser_path),
        f"--app={url}",
        f"--user-data-dir={profile_dir}",
        "--no-first-run",
        "--no-default-browser-check",
        "--disable-background-mode",
        "--disable-extensions",
        f"--window-size={int(width)},{int(height)}",
    ]


def launch_app_window(
    url: str,
    *,
    browser_path: str | None = None,
    profile_dir: str | os.PathLike[str] | None = None,
    launcher: Callable[[str], Any] | None = None,
    width: int = APP_WIDTH,
    height: int = APP_HEIGHT,
) -> Any:
    """Launch the standalone app window.

    ``launcher`` is a test/integration seam receiving the URL; it may return a
    ``subprocess.Popen``-like object. Returns None when no Chromium browser is found.
    """
    if launcher is not None:
        return launcher(url)
    browser = browser_path or find_app_browser()
    if not browser:
        return None
    if not Path(browser).is_file():
        raise AppError(f"app browser not found: {browser}")
    profile = Path(profile_dir) if profile_dir else app_profile_dir()
    harden_private_dir(profile)
    cmd = build_app_window_command(url, browser, profile, width=width, height=height)
    try:
        return subprocess.Popen(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    except OSError as exc:
        raise AppError(f"could not launch app window: {type(exc).__name__}") from exc


def launch_pywebview(url: str) -> bool:
    """Open a native webview window if the optional ``.[desktop]`` dependency exists."""
    try:
        import webview  # type: ignore
    except Exception:  # noqa: BLE001 - optional dependency missing/broken
        return False
    try:
        webview.create_window(APP_NAME, url, width=APP_WIDTH, height=APP_HEIGHT, min_size=(APP_MIN_WIDTH, APP_MIN_HEIGHT))
        webview.start()
        return True
    except Exception:  # noqa: BLE001
        return False


def run_app(
    db_path: str = "cover.db",
    *,
    port: int = 8765,
    browser_path: str | None = None,
    profile_dir: str | os.PathLike[str] | None = None,
    no_window: bool = False,
    launcher: Callable[[str], Any] | None = None,
    wait: bool = True,
) -> int:
    """Run COVER as a desktop-style app until its window is closed (or Ctrl+C)."""
    app_server = start_app_server(db_path, port=port)
    try:
        print(f"COVER app ready at {app_server.url} (db: {os.path.abspath(db_path)})", flush=True)
        if no_window:
            if wait:
                try:
                    while True:
                        time.sleep(1)
                except KeyboardInterrupt:
                    pass
            return 0
        proc = launch_app_window(app_server.url, browser_path=browser_path, profile_dir=profile_dir, launcher=launcher)
        if proc is not None:
            if wait:
                try:
                    proc.wait()
                except KeyboardInterrupt:
                    pass
            return 0
        if launcher is not None:
            if wait:
                try:
                    while True:
                        time.sleep(1)
                except KeyboardInterrupt:
                    pass
            return 0
        if launch_pywebview(app_server.url):
            return 0
        # Last resort: default browser (still local-only, but has browser chrome).
        webbrowser.open(app_server.url)
        print("No Edge/Chrome/pywebview app window found; opened in your default browser.")
        print("Tip: install Edge/Chrome or run: pip install \".[desktop]\" for a native app window.")
        print("Press Enter to close COVER (or Ctrl+C).", flush=True)
        if wait:
            try:
                if sys.stdin and sys.stdin.isatty():
                    input()
                else:
                    while True:
                        time.sleep(1)
            except (KeyboardInterrupt, EOFError):
                pass
        return 0
    finally:
        app_server.stop()
