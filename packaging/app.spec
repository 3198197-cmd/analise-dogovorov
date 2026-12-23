# PyInstaller: python -m PyInstaller packaging/app.spec
from pathlib import Path

root = Path(SPECPATH).parent
a = Analysis(
    [str(root / "dogovor" / "__main__.py")],
    pathex=[str(root)],
    datas=[(str(root / "dogovor" / "web"), "dogovor/web"), (str(root / "dogovor" / "BUILD"), "dogovor")],
    hiddenimports=["webview.platforms.winforms", "webview.platforms.edgechromium"],
    excludes=["numpy", "PIL", "pytest"],
)
exe = EXE(PYZ(a.pure), a.scripts, exclude_binaries=True, name="ReestrDogovorov",
          console=False, icon=str(root / "packaging" / "app.ico"))
COLLECT(exe, a.binaries, a.datas, name="ReestrDogovorov")
