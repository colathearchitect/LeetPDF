# SPDX-FileCopyrightText: 2026 colathearchitect
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Pornirea aplicației cu interfață: python -m leetpdf [fișiere.pdf]"""
import getpass
import json
import multiprocessing
import os
import sys


def main():
    multiprocessing.freeze_support()
    from PySide6.QtNetwork import QLocalServer, QLocalSocket  # doar canal local între ferestre, fără rețea
    from PySide6.QtWidgets import QApplication
    files = [os.path.abspath(a) for a in sys.argv[1:] if not a.startswith("-")]
    app = QApplication(sys.argv)
    app.setApplicationName("LeetPDF")
    from leetpdf.core import paths, winassoc
    exe = winassoc.gui_exe()
    if exe:  # apare în „Open with” și rămâne corect și dacă folderul a fost mutat
        try:
            winassoc.register(exe)
        except OSError:
            pass
    name = f"LeetPDF-636f6c61-7468-6561-7263-686974656374-{getpass.getuser()}-{os.environ.get('LEETPDF_HOME', '')}".replace("\\", "_").replace(":", "")
    sock = QLocalSocket()
    sock.connectToServer(name)
    if sock.waitForConnected(300):  # aplicația rulează deja: fișierele devin file în fereastra ei
        sock.write(json.dumps(files).encode())
        sock.waitForBytesWritten(2000)
        sock.disconnectFromServer()
        return
    from leetpdf.ui.theme import theme
    from leetpdf.ui.window import Window
    if "windows11" in [k.lower() for k in __import__("PySide6.QtWidgets", fromlist=["x"]).QStyleFactory.keys()]:
        app.setStyle("windows11")
    theme.apply(app)
    w = Window()
    server = QLocalServer(app)
    server.setSocketOptions(QLocalServer.SocketOption.UserAccessOption)
    server.listen(name)

    def incoming():
        c = server.nextPendingConnection()

        def read():
            try:
                got = json.loads(bytes(c.readAll()).decode())
            except ValueError:
                return
            w.open_many([f for f in got if f.lower().endswith(".pdf")])
            w.setWindowState(w.windowState() & ~w.windowState().WindowMinimized)
            w.activateWindow()
            w.raise_()
        c.disconnected.connect(read)
    server.newConnection.connect(incoming)
    w.show()
    w.open_many(files)
    code = app.exec()
    if w.remove_on_exit:
        server.close()
        winassoc.unregister()
        paths.remove_data()
        if exe:  # un program nu își poate șterge propriul folder cât rulează: îl arătăm, gata de șters
            os.startfile(os.path.dirname(os.path.dirname(exe)))
    sys.stdout and sys.stdout.flush()
    os._exit(code)


if __name__ == "__main__":
    main()
