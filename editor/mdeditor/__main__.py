"""Start: python -m mdeditor (from the editor folder) or START.cmd."""
import os
import sys

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QApplication, QMessageBox

from . import settings as S


def main():
    app = QApplication(sys.argv)
    app.setStyle("Fusion")
    app.setApplicationName("SRW OG MD Translation Workbench")
    st = S.Settings()
    if not st["rpcs3"]:
        guess = os.path.join(os.path.dirname(st["repo"]), "..", "rpcs3-v0.0.21-13343-59a0cf94_win64")
        for cand in (os.path.normpath(guess), os.path.join(os.path.expanduser("~"), "RPCS3")):
            if os.path.isdir(cand):
                st["rpcs3"] = cand
                st["game_usrdir"] = st["game_usrdir"] or S.game_from_rpcs3(cand)
                break
    if not os.path.isdir(st.worksheets):
        QMessageBox.critical(None, "Мастерская перевода",
                             "Не найдена папка worksheets в %s.\nПоложите папку editor в корень проекта перевода."
                             % st["repo"])
        return 1
    from .ui_main import Main
    w = Main(st)
    w.show()
    return app.exec()


if __name__ == "__main__":
    sys.exit(main())
