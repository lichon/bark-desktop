# Global hotkey to show the main message window

## Goal
A system-wide shortcut that brings the main message (history) window to the
front, even when the app is minimised to the tray.

## Design
- Pure parser `bark_pc/platform/hotkey.py`: `"Ctrl+Alt+M"` -> Win32 modifier
  mask + virtual-key code. Case/space insensitive, `MOD_NOREPEAT`, and
  `""`/`off`/`none` mean "disabled". No Windows API import, so the settings UI
  and `core.config` can reuse it.
- Win32 backend `bark_pc/platform/windows/hotkey.py`: `GlobalHotkey` owns a
  dedicated pump thread (WM_HOTKEY is delivered to the thread that called
  `RegisterHotKey`), alternates `PeekMessage` dispatch with pending
  register/unregister commands.
- `Settings.hotkey` (default `"Ctrl+Alt+M"`, `""` disables) + validation that
  warns and falls back to the default on a bad value.
- `BarkApp`: register on startup, re-register on settings change, stop on
  shutdown. Callback -> `open_history()` (the proven "show window" path).
- Settings dialog: a "Global hotkey" field in the Maintenance tab.

## Tasks
- [x] Explore app/tray/settings structure
- [x] `bark_pc/platform/hotkey.py` (pure parser + constants)
- [x] `bark_pc/platform/windows/hotkey.py` (GlobalHotkey Win32 backend)
- [x] `Settings.hotkey` field + validation in `core/config.py`
- [x] Wire into `app.py` (start / re-register / stop)
- [x] Settings dialog field (Maintenance tab) + load/save
- [x] e2e script `scripts/e2e/global_hotkey.py`
- [x] Remove the obsolete `scripts/e2e/apns_device_activate.py`
- [x] Verify: e2e + existing test suite + ruff

## Review
Verified on this Windows machine:

- `scripts/e2e/global_hotkey.py` -> **all checks passed** (exit 0):
  - parser: valid/insensitive/disable aliases, rejects incomplete + unknown keys
  - settings: default, custom round-trip, invalid -> default + warning, empty stays disabled
  - Win32: `RegisterHotKey` succeeds, pump thread runs, a posted `WM_HOTKEY`
    reaches the callback, empty hotkey unregisters, `stop()` shuts the thread down
- `pytest tests/unit tests/ui -m "not slow"` -> **601 passed**, 0 failed
- `ruff check bark_pc/ scripts/e2e/global_hotkey.py` -> clean

Notes:
- Nothing committed (per workflow); the `apns_device_activate.py` deletion is
  staged, the rest is unstaged/untracked.
- OS-level physical-keypress -> WM_HOTKEY delivery is guaranteed once
  `RegisterHotKey` succeeds, which the e2e proves; the e2e drives the message
  via `PostThreadMessage` so it stays reliable without a foreground desktop.