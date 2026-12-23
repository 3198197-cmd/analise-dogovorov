"""Запуск программы."""
from __future__ import annotations

import argparse
import json
import sys
import threading
import time
import traceback
from pathlib import Path

from dogovor import APP_NAME, BUILD
from dogovor.server import AppState, config_dir, make_server


def has_webview2() -> bool:
    """Без WebView2 pywebview молча берёт движок IE, где интерфейс не работает."""
    import winreg

    guid = r"Microsoft\EdgeUpdate\Clients\{F3017226-FE2A-4295-8BDF-00C3A9A7E4C5}"
    for root, sub in ((winreg.HKEY_LOCAL_MACHINE, "SOFTWARE\\WOW6432Node\\"), (winreg.HKEY_LOCAL_MACHINE, "SOFTWARE\\"),
                      (winreg.HKEY_CURRENT_USER, "SOFTWARE\\")):
        try:
            with winreg.OpenKey(root, sub + guid) as k:
                if winreg.QueryValueEx(k, "pv")[0] not in ("", "0.0.0.0"):
                    return True
        except OSError:
            pass
    return False


def run_window(state: AppState) -> None:
    import webview

    srv, _ = make_server(state)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    webview.settings["ALLOW_DOWNLOADS"] = True
    win = webview.create_window(APP_NAME, f"http://127.0.0.1:{srv.server_port}/",
                                width=1360, height=860, min_size=(900, 600), text_select=True)

    def pick() -> str:
        kind = webview.FileDialog.FOLDER if hasattr(webview, "FileDialog") else webview.FOLDER_DIALOG
        res = win.create_file_dialog(kind, directory=state.settings["folder"] or "")
        return res[0] if res else ""

    state.pick_folder = pick
    webview.start(gui="edgechromium", private_mode=True)


def run_browser(state: AppState) -> None:
    """Запасной режим: интерфейс в обычном браузере."""
    import webbrowser

    def pick() -> str:
        import tkinter
        from tkinter import filedialog

        root = tkinter.Tk()
        root.withdraw()
        root.attributes("-topmost", True)
        try:
            return filedialog.askdirectory(parent=root, title="Папка с договорами") or ""
        finally:
            root.destroy()

    state.pick_folder = pick
    srv, _ = make_server(state)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    webbrowser.open(f"http://127.0.0.1:{srv.server_port}/")
    # Страница опрашивает сервер; фоновые вкладки браузер тормозит до 1 запроса в минуту
    while time.monotonic() - state.last_seen < 240:
        time.sleep(5)


def selftest(folder: str, out: str) -> None:
    """Проверка собранного exe в CI: полный проход без окна."""
    from dogovor import export, registry

    items, failures = registry.scan(Path(folder))
    reg = registry.build(items, failures)
    res = {"build": BUILD, "registry": reg, "xlsx": len(export.to_xlsx(reg)), "html": len(export.to_html(reg))}
    if sys.platform == "win32":
        import webview  # noqa: F401
        import webview.platforms.winforms  # noqa: F401  (pythonnet и WebView2 попали в сборку)

        res["webview2"] = has_webview2()
    Path(out).write_text(json.dumps(res, ensure_ascii=False, indent=1), encoding="utf-8")


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--selftest", nargs=2, metavar=("FOLDER", "OUT"))
    ap.add_argument("--serve", type=int, metavar="PORT", help="только веб-интерфейс (для разработки)")
    ap.add_argument("--folder", help="сразу проанализировать папку")
    args = ap.parse_args()
    if args.selftest:
        return selftest(*args.selftest)
    state = AppState()
    folder = args.folder or state.settings["folder"]
    if folder and Path(folder).is_dir():
        state.start_scan(folder)
    if args.serve:
        srv, _ = make_server(state, "0.0.0.0", args.serve, public=True)
        return srv.serve_forever()
    if sys.platform == "win32" and has_webview2():
        run_window(state)
    else:
        run_browser(state)


if __name__ == "__main__":
    try:
        main()
    except Exception:
        # У оконного exe нет консоли — ошибка остаётся в журнале
        config_dir().mkdir(parents=True, exist_ok=True)
        (config_dir() / "error.log").write_text(traceback.format_exc(), encoding="utf-8")
        raise
