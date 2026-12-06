"""Global hotkey via the Win32 ``RegisterHotKey`` API.

A dedicated pump thread owns the registration: ``WM_HOTKEY`` is delivered to the
queue of the thread that called ``RegisterHotKey``, so registering and pumping
must happen on the same thread.  The thread alternates between applying pending
register/unregister commands and dispatching hotkey messages with
``PeekMessage``, which keeps re-registration responsive without blocking on
``GetMessage``.  Only this module touches the Windows API; the hotkey grammar
lives in :mod:`bark_pc.platform.hotkey`.
"""

from __future__ import annotations

import ctypes
import logging
import queue
import sys
import threading
from ctypes import wintypes

from ..hotkey import MOD_NOREPEAT, parse_hotkey

logger = logging.getLogger("bark_pc.platform.windows.hotkey")

WM_HOTKEY = 0x0312
PM_REMOVE = 0x0001
# Hotkey identifiers are scoped to the registering thread, so a fixed id is safe.
HOTKEY_ID = 0x00B4

if sys.platform == "win32":  # pragma: no cover - exercised on Windows only
    _user32 = ctypes.windll.user32
    _kernel32 = ctypes.windll.kernel32
else:  # pragma: no cover - keeps the module importable off Windows
    _user32 = None
    _kernel32 = None

_NO_COMMAND = object()


class GlobalHotkey:
    """Register one system-wide hotkey and call back when it fires."""

    def __init__(self, on_hotkey):
        self._on_hotkey = on_hotkey
        self._commands: queue.Queue = queue.Queue()
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None
        self._thread_lock = threading.Lock()
        self._registered = threading.Event()
        self._hotkey_id = HOTKEY_ID
        self._thread_id: int | None = None

    # -- public API ------------------------------------------------------ #
    def register(self, text: str | None) -> None:
        """Register ``text`` (or clear the hotkey when it is empty/invalid)."""
        if _user32 is None:
            return
        try:
            parsed = parse_hotkey(text)
        except ValueError as exc:
            logger.warning("ignoring invalid global hotkey %r: %s", text, exc)
            parsed = None
        with self._thread_lock:
            if self._thread is None and parsed is None:
                return  # nothing to register and no pump running yet
            self._start_thread_locked()
            self._commands.put(parsed)

    def stop(self) -> None:
        """Unregister the hotkey and shut the pump thread down."""
        self._stop.set()
        with self._thread_lock:
            thread = self._thread
            self._thread = None
        if thread is not None:
            thread.join(timeout=2.0)

    # -- pump thread ----------------------------------------------------- #
    def _start_thread_locked(self) -> None:
        if self._thread is None or not self._thread.is_alive():
            self._thread = threading.Thread(
                target=self._run, name="global-hotkey", daemon=True
            )
            self._thread.start()

    def _run(self) -> None:
        self._thread_id = _kernel32.GetCurrentThreadId()
        registered = False
        message = wintypes.MSG()
        while not self._stop.is_set():
            try:
                parsed = self._commands.get_nowait()
            except queue.Empty:
                parsed = _NO_COMMAND
            if parsed is not _NO_COMMAND:
                if registered:
                    _user32.UnregisterHotKey(None, self._hotkey_id)
                    registered = False
                    self._registered.clear()
                if parsed is not None:
                    modifiers, vk = parsed
                    if _user32.RegisterHotKey(
                        None, self._hotkey_id, modifiers | MOD_NOREPEAT, vk
                    ):
                        registered = True
                        self._registered.set()
                    else:
                        logger.warning(
                            "could not register the global hotkey (error %s)",
                            _kernel32.GetLastError(),
                        )
            while _user32.PeekMessageW(
                ctypes.byref(message), None, 0, 0, PM_REMOVE
            ):
                if message.message == WM_HOTKEY and message.wParam == self._hotkey_id:
                    self._on_hotkey()
            self._stop.wait(0.05)
        if registered:
            _user32.UnregisterHotKey(None, self._hotkey_id)
        self._thread_id = None