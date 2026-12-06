#!/usr/bin/env python
"""End-to-end: Esc hides the main message window.

Builds a real Tk root plus a real `HistoryWindow` backed by a real (temporary)
SQLite database, shows it, then synthesises a physical Escape keypress with
`event_generate` from inside the message list and from inside the composer
entry.  The window must end up withdrawn (the same as clicking the title bar's
X), and `show()` must bring it back.

    .venv/Scripts/python scripts/e2e/history_escape.py
"""

from __future__ import annotations

import sys
import tempfile
import tkinter as tk
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from bark_pc.core.db import Database  # noqa: E402
from bark_pc.core.models import Notification  # noqa: E402
from bark_pc.ui.history_window import HistoryWindow  # noqa: E402

FAILURES: list[str] = []


def check(condition: bool, message: str) -> None:
    print(f"  [{'ok' if condition else 'FAIL'}] {message}")
    if not condition:
        FAILURES.append(message)


def pump(root: tk.Misc, seconds: float = 0.3) -> None:
    root.update_idletasks()
    root.update()
    import time

    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        root.update()
        time.sleep(0.01)


def press_escape(root: tk.Misc, widget, keysym: str = "Escape") -> None:
    widget.focus_set()
    root.update()
    widget.event_generate(f"<KeyPress-{keysym}>")
    widget.event_generate(f"<KeyRelease-{keysym}>")
    pump(root)


def main() -> int:
    with tempfile.TemporaryDirectory() as tmp:
        root = tk.Tk()
        root.withdraw()
        try:
            with Database(Path(tmp) / "history.db") as db:
                db.insert_notification(
                    Notification(title="Hello", body="first message", source_server="local")
                )
                window = HistoryWindow(root, db=db, callbacks={"can_send_message": lambda: False})
                window.show()
                pump(root)
                check(window.window.state() == "normal", "window is visible after show()")
                check(len(window.tree.get_children()) == 1, "stored notification is listed")

                press_escape(root, window.tree)
                check(
                    window.window.state() == "withdrawn",
                    "Esc in the message list hides the window",
                )

                window.show()
                pump(root)
                check(window.window.state() == "normal", "show() unhides it again")

                press_escape(root, window.message_entry)
                check(
                    window.window.state() == "withdrawn",
                    "Esc in the composer entry hides the window",
                )

                press_escape(root, window.body_text)
                check(window.window.state() == "withdrawn", "Esc in the detail pane hides it")

                window.destroy()
        finally:
            root.destroy()

    if FAILURES:
        print(f"\n{len(FAILURES)} check(s) failed:")
        for message in FAILURES:
            print(f"  - {message}")
        return 1
    print("\nall checks passed")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())