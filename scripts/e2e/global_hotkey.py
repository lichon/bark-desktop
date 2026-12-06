#!/usr/bin/env python
"""End-to-end: global hotkey grammar, persistence and Win32 registration.

Runs the real parser, the persisted Settings round-trip (including the
invalid -> default fallback and empty -> disabled) and — on Windows — that
``GlobalHotkey`` really registers with ``RegisterHotKey``, dispatches
``WM_HOTKEY`` to the callback and unregisters on change/stop.  Dispatch is
verified with ``PostThreadMessage`` so the check stays reliable without a
foreground input desktop; the OS turning a physical keypress into ``WM_HOTKEY``
is guaranteed once ``RegisterHotKey`` succeeds.

    .venv/Scripts/python scripts/e2e/global_hotkey.py
"""

from __future__ import annotations

import json
import sys
import tempfile
import threading
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from bark_pc.core.config import Paths, Settings, SettingsStore  # noqa: E402
from bark_pc.platform.hotkey import (  # noqa: E402
    MOD_ALT,
    MOD_CONTROL,
    MOD_SHIFT,
    MOD_WIN,
    parse_hotkey,
)

IS_WINDOWS = sys.platform == "win32"
FAILURES: list[str] = []


def check(condition: bool, message: str) -> None:
    print(f"  [{'ok' if condition else 'FAIL'}] {message}")
    if not condition:
        FAILURES.append(message)


def test_parser() -> None:
    print("parser")
    check(parse_hotkey("Ctrl+Alt+M") == (MOD_CONTROL | MOD_ALT, ord("M")), "Ctrl+Alt+M parses")
    check(
        parse_hotkey("ctrl + alt + m") == (MOD_CONTROL | MOD_ALT, ord("M")),
        "case/space insensitive",
    )
    check(
        parse_hotkey("Win+Shift+S") == (MOD_WIN | MOD_SHIFT, ord("S")),
        "Win+Shift+S parses",
    )
    check(parse_hotkey("") is None, "empty string disables")
    check(parse_hotkey("off") is None, "'off' disables")
    check(parse_hotkey("none") is None, "'none' disables")
    for bad in ("Ctrl+Alt+", "F5", "Ctrl+Bogus", "Ctrl++"):
        try:
            parse_hotkey(bad)
        except ValueError:
            check(True, f"{bad!r} is rejected")
        else:
            check(False, f"{bad!r} is rejected")


def test_settings() -> None:
    print("settings persistence")
    check(Settings().hotkey == "Ctrl+Alt+M", "default hotkey is Ctrl+Alt+M")
    with tempfile.TemporaryDirectory() as tmp:
        paths = Paths(app_dir=Path(tmp))
        paths.ensure_dirs()

        SettingsStore(paths).update(hotkey="Ctrl+Alt+F7")
        reloaded = SettingsStore(paths).load()
        check(reloaded.hotkey == "Ctrl+Alt+F7", "custom hotkey round-trips")

        paths.settings_path.write_text(
            json.dumps({"hotkey": "not a hotkey"}), encoding="utf-8"
        )
        fallback = SettingsStore(paths).load()
        check(fallback.hotkey == "Ctrl+Alt+M", "invalid hotkey falls back to default")
        check(any("hotkey" in warning for warning in fallback.warnings), "invalid hotkey warns")

        SettingsStore(paths).update(hotkey="")
        disabled = SettingsStore(paths).load()
        check(disabled.hotkey == "", "empty hotkey stays disabled")


def test_windows_hotkey() -> None:
    print("win32 registration + dispatch")
    import ctypes

    from bark_pc.platform.windows.hotkey import HOTKEY_ID, WM_HOTKEY, GlobalHotkey

    fired = threading.Event()
    hotkey = GlobalHotkey(on_hotkey=fired.set)

    hotkey.register("Ctrl+Alt+F24")
    check(hotkey._registered.wait(2.0), "RegisterHotKey succeeds")
    check(hotkey._thread_id is not None, "pump thread is running")

    ctypes.windll.user32.PostThreadMessageW(hotkey._thread_id, WM_HOTKEY, HOTKEY_ID, 0)
    check(fired.wait(2.0), "WM_HOTKEY dispatches to the callback")

    hotkey.register("")
    deadline = time.monotonic() + 2.0
    while hotkey._registered.is_set() and time.monotonic() < deadline:
        time.sleep(0.02)
    check(not hotkey._registered.is_set(), "empty hotkey unregisters")

    hotkey.stop()
    check(hotkey._thread is None, "stop() shuts the pump thread down")


def main() -> int:
    test_parser()
    test_settings()
    if IS_WINDOWS:
        test_windows_hotkey()
    else:
        print("win32 registration + dispatch (skipped: not Windows)")
    if FAILURES:
        print(f"\n{len(FAILURES)} check(s) failed:")
        for message in FAILURES:
            print(f"  - {message}")
        return 1
    print("\nall checks passed")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())