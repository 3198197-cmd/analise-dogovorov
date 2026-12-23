"""Локальный сервер: отдаёт HTML-интерфейс и API. Наружу не открывается."""
from __future__ import annotations

import json
import os
import re
import secrets
import subprocess
import sys
import threading
import time
from datetime import date
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, quote, urlsplit

from . import APP_NAME, BUILD, export, registry


def config_dir() -> Path:
    base = os.environ.get("APPDATA") or os.path.join(Path.home(), ".config")
    return Path(base) / "ReestrDogovorov"


class AppState:
    def __init__(self, settings_file: Path | None = None, pick_folder=None):
        self.file = settings_file or config_dir() / "settings.json"
        self.pick_folder = pick_folder
        self.lock = threading.RLock()
        self.settings = {"folder": "", "threshold": 30, "own": "", "overrides": {}}
        try:
            self.settings.update(json.loads(self.file.read_text(encoding="utf-8")))
        except (OSError, ValueError):
            pass
        self.folder: Path | None = None
        self.items: list = []
        self.failures: list = []
        self.error = ""
        self.progress = {"running": False, "done": 0, "total": 0, "file": ""}
        self.scanned = False
        self.last_seen = time.monotonic()
        self.ui_ready = False

    def save(self):
        self.file.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.file.with_suffix(".tmp")
        tmp.write_text(json.dumps(self.settings, ensure_ascii=False, indent=1), encoding="utf-8")
        tmp.replace(self.file)

    def overrides(self) -> dict:
        return self.settings["overrides"].setdefault(str(self.folder), {})

    def start_scan(self, folder: str):
        path = Path(folder.strip().strip('"')).expanduser()
        with self.lock:
            if self.progress["running"]:
                return
            if not folder.strip() or not path.is_dir():
                raise ValueError("Папка не найдена. Проверьте путь")
            self.error = ""
            self.progress = {"running": True, "done": 0, "total": 0, "file": ""}
        threading.Thread(target=self._scan, args=(path.resolve(),), daemon=True).start()

    def _scan(self, path: Path):
        def on(done, total, file):
            self.progress = {"running": True, "done": done, "total": total, "file": file}
        try:
            items, failures = registry.scan(path, on)
            with self.lock:
                self.folder, self.items, self.failures, self.scanned = path, items, failures, True
                self.settings["folder"] = str(path)
                self.save()
        except Exception as e:
            self.error = f"Анализ прерван: {e}"
        finally:
            self.progress = {**self.progress, "running": False}

    def registry(self) -> dict | None:
        with self.lock:
            if not self.scanned:
                return None
            reg = registry.build(self.items, self.failures, threshold=self.settings["threshold"],
                                 own=self.settings["own"], overrides=self.overrides())
            reg["folder"] = str(self.folder)
            return reg

    def full(self) -> dict:
        return {"folder": self.settings["folder"], "progress": self.progress, "error": self.error,
                "registry": None if self.progress["running"] else self.registry()}

    def set_override(self, body: dict):
        with self.lock:
            known = {i.id for i in self.items}
            if body.get("id") not in known:
                raise ValueError("Документ не найден. Обновите реестр")
            cur = dict(self.overrides().get(body["id"], {}))
            for k in ("end", "note", "link"):
                if k in body:
                    v = str(body[k] or "").strip()
                    if k == "end" and v:
                        date.fromisoformat(v)
                    cur[k] = v[:2000]
            cur = {k: v for k, v in cur.items() if v}
            if cur:
                self.overrides()[body["id"]] = cur
            else:
                self.overrides().pop(body["id"], None)
            self.save()

    def set_settings(self, body: dict):
        with self.lock:
            if "threshold" in body:
                self.settings["threshold"] = max(1, min(365, int(body["threshold"])))
            if "own" in body:
                self.settings["own"] = str(body["own"])
            self.save()

    def open_file(self, doc_id: str, reveal: bool):
        # Открываются только файлы, попавшие в реестр
        paths = {i.id: i.path for i in self.items} | {f.id: f.path for f in self.failures}
        path = paths.get(doc_id)
        if not path or not path.exists():
            raise ValueError("Файл не найден. Возможно, его переместили — обновите реестр")
        if sys.platform != "win32":
            raise ValueError("Открытие файлов работает в установленной программе Windows")
        if reveal:
            subprocess.Popen(f'explorer /select,"{path}"')
        else:
            os.startfile(path)  # noqa: S606


def make_server(state: AppState, host="127.0.0.1", port=0, *, public=False) -> tuple[ThreadingHTTPServer, str]:
    token = secrets.token_urlsafe(24)

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *a):
            pass

        def _send(self, code, body: bytes, ctype="application/json; charset=utf-8", extra=()):
            self.send_response(code)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.send_header("X-Content-Type-Options", "nosniff")
            for k, v in extra:
                self.send_header(k, v)
            self.end_headers()
            self.wfile.write(body)

        def _json(self, obj, code=200):
            self._send(code, json.dumps(obj, ensure_ascii=False).encode("utf-8"))

        def _host_ok(self):
            # Защита от DNS rebinding: чужой сайт не должен достучаться до реестра
            return public or re.fullmatch(r"(127\.0\.0\.1|localhost)(:\d+)?", self.headers.get("Host", ""))

        def _auth(self, query):
            got = self.headers.get("X-Token") or (query.get("token") or [""])[0]
            return secrets.compare_digest(got.encode(), token.encode())

        def do_GET(self):
            url = urlsplit(self.path)
            q = parse_qs(url.query)
            if not self._host_ok():
                return self._json({"error": "Запрещено"}, 403)
            if url.path == "/":
                page = export.render_page({"token": token, "app": APP_NAME, "build": BUILD,
                                           "canPick": state.pick_folder is not None})
                return self._send(200, page.encode("utf-8"), "text/html; charset=utf-8")
            if url.path == "/favicon.ico":
                return self._send(204, b"")
            if url.path == "/health":  # для проверки сборки: страница открылась и опросила API
                return self._json({"ui": state.ui_ready})
            if not self._auth(q):
                return self._json({"error": "Нет доступа"}, 403)
            state.last_seen = time.monotonic()
            if url.path == "/api/state":
                state.ui_ready = True
                return self._json(state.full())
            if url.path in ("/api/export.xlsx", "/api/export.html"):
                reg = state.registry()
                if not reg:
                    return self._json({"error": "Реестр ещё не сформирован"}, 409)
                ext = url.path.rsplit(".", 1)[1]
                body = export.to_xlsx(reg) if ext == "xlsx" else export.to_html(reg)
                ctype = ("application/vnd.openxmlformats-officedocument.spreadsheetml.sheet" if ext == "xlsx"
                         else "text/html; charset=utf-8")
                name = quote(f"Реестр договоров {date.today():%Y-%m-%d}.{ext}")
                return self._send(200, body, ctype, [(
                    "Content-Disposition", f"attachment; filename=\"reestr.{ext}\"; filename*=UTF-8''{name}")])
            return self._json({"error": "Не найдено"}, 404)

        def do_POST(self):
            url = urlsplit(self.path)
            try:
                raw = self.rfile.read(min(int(self.headers.get("Content-Length") or 0), 100_000))
                if not self._host_ok() or not self._auth({}):
                    return self._json({"error": "Нет доступа"}, 403)
                body = json.loads(raw or b"{}")
                if url.path == "/api/scan":
                    state.start_scan(str(body.get("folder", "")))
                elif url.path == "/api/pick":
                    return self._json({"folder": state.pick_folder() if state.pick_folder else ""})
                elif url.path == "/api/settings":
                    state.set_settings(body)
                elif url.path == "/api/override":
                    state.set_override(body)
                elif url.path == "/api/open":
                    state.open_file(str(body.get("id", "")), bool(body.get("reveal")))
                    return self._json({"ok": True})
                else:
                    return self._json({"error": "Не найдено"}, 404)
                return self._json(state.full())
            except ValueError as e:
                return self._json({"error": str(e)}, 400)
            except OSError as e:
                return self._json({"error": f"Ошибка доступа к файлу: {e.strerror or e}"}, 500)

    srv = ThreadingHTTPServer((host, port), Handler)
    srv.daemon_threads = True
    return srv, token
