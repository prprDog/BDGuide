"""应用入口。"""
from __future__ import annotations

import sys

from PySide6.QtWidgets import QApplication

from . import store
from .recognition import window as W
from .ui.main_window import GuideWindow


def main() -> int:
    W.set_dpi_aware()
    app = QApplication(sys.argv)
    app.setApplicationName("BD2 战术指南")
    app.setOrganizationName("bd2guide")
    app.setQuitOnLastWindowClosed(True)

    guide = store.load_guide()
    win = GuideWindow(guide)
    win.show()
    return app.exec()


if __name__ == "__main__":
    raise SystemExit(main())
