"""Platform-neutral parsing of a global-hotkey specification.

A hotkey is a string such as ``"Ctrl+Alt+M"``.  :func:`parse_hotkey` turns it
into the Windows modifier mask + virtual-key code that ``RegisterHotKey``
expects, so the Win32 backend stays thin and the parser can be reused by the
settings UI and validated in ``core.config`` without importing any Windows API.
"""

from __future__ import annotations

# Win32 modifier flags (see ModifyMenu / RegisterHotKey documentation).
MOD_ALT = 0x0001
MOD_CONTROL = 0x0002
MOD_SHIFT = 0x0004
MOD_WIN = 0x0008
# Windows 8+: do not auto-repeat while the key is held down.
MOD_NOREPEAT = 0x4000

_MODIFIER_KEYS = {
    "ctrl": MOD_CONTROL,
    "control": MOD_CONTROL,
    "alt": MOD_ALT,
    "shift": MOD_SHIFT,
    "win": MOD_WIN,
    "windows": MOD_WIN,
    "super": MOD_WIN,
    "meta": MOD_WIN,
}

# Virtual-key codes for the keys a hotkey may use.  Letters and digits map to
# their ASCII codes; the rest are the Win32 VK values.
_VIRTUAL_KEYS = {
    "space": 0x20,
    "enter": 0x0D,
    "return": 0x0D,
    "tab": 0x09,
    "esc": 0x1B,
    "escape": 0x1B,
    "backspace": 0x08,
    "delete": 0x2E,
    "insert": 0x2D,
    "home": 0x24,
    "end": 0x23,
    "pageup": 0x21,
    "pagedown": 0x22,
    "up": 0x26,
    "down": 0x28,
    "left": 0x25,
    "right": 0x27,
    **{f"f{index}": 0x70 + index for index in range(1, 25)},
}


def _virtual_key(token: str) -> int:
    key = token.upper()
    if len(token) == 1 and ("A" <= key <= "Z" or "0" <= key <= "9"):
        return ord(key)
    lowered = token.lower()
    if lowered in _VIRTUAL_KEYS:
        return _VIRTUAL_KEYS[lowered]
    raise ValueError(f"unknown key {token!r}")


def parse_hotkey(text: str | None) -> tuple[int, int] | None:
    """Parse ``"Ctrl+Alt+M"`` into ``(modifier mask, virtual-key code)``.

    Returns ``None`` for a disabled hotkey (empty, or ``"off"``/``"none"``).
    Raises :class:`ValueError` when the text is not a valid combination.  At
    least one modifier is required so a plain key is never captured
    system-wide.
    """
    if text is None:
        return None
    stripped = text.strip()
    if not stripped or stripped.lower() in {"off", "none", "disabled"}:
        return None
    tokens = [token.strip() for token in stripped.split("+")]
    if any(not token for token in tokens):
        raise ValueError("empty part in hotkey specification")
    modifiers = 0
    key: int | None = None
    for token in tokens:
        lowered = token.lower()
        if lowered in _MODIFIER_KEYS:
            modifiers |= _MODIFIER_KEYS[lowered]
        elif key is None:
            key = _virtual_key(token)
        else:
            raise ValueError(f"more than one key in {text!r}")
    if key is None:
        raise ValueError(f"missing key in {text!r}")
    if not modifiers:
        raise ValueError(
            "a hotkey needs at least one modifier (Ctrl, Alt, Shift or Win)"
        )
    return modifiers, key