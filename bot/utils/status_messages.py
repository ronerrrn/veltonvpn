"""Paired startup and shutdown status notifications for admins."""

from __future__ import annotations

import json
from pathlib import Path
import secrets
from typing import Optional

STATUS_PAIRS: tuple[tuple[str, str], ...] = (
    ("не але", "але"),
    ("блин","эй йоу"),
    ("минус бот", "плюс бот"),
    ("пакеты кончились", "купил пакет с пакетами"),
    ("ушел трогать траву", "трава без впн не грузится"),
    ("туннель ведет не туда", "теперь туда"),
    ("пока", "привет"),
    ("я ухожу из этого бизнеса", "меня заскамили, я вернулся"),
    ("ухожу в афк", "готов воркать"),
    ("сори я спать", "проснулся"),
    ("сплю", "встал"),
    ("офф", "он"),
)

DEFAULT_STATE_PATH = (
    Path(__file__).resolve().parents[2] / "logs" / ".bot_status_pair.json"
)


def _read_state(state_path: Path) -> dict:
    try:
        raw = json.loads(state_path.read_text(encoding="utf-8"))
        return raw if isinstance(raw, dict) else {}
    except (OSError, ValueError):
        return {}


def _write_state(state_path: Path, data: dict) -> None:
    try:
        state_path.parent.mkdir(parents=True, exist_ok=True)
        state_path.write_text(json.dumps(data), encoding="utf-8")
    except OSError:
        pass


def _valid_index(value: object) -> Optional[int]:
    if isinstance(value, bool):
        return None
    if isinstance(value, int) and 0 <= value < len(STATUS_PAIRS):
        return value
    return None


def _pick_random_index(exclude: Optional[int] = None) -> int:
    candidates = [i for i in range(len(STATUS_PAIRS)) if i != exclude]
    if not candidates:
        candidates = list(range(len(STATUS_PAIRS)))
    return secrets.choice(candidates)


def pick_shutdown_message(state_path: Path = DEFAULT_STATE_PATH) -> str:
    """Pick a random stop phrase and persist its pair for the next startup."""
    state = _read_state(state_path)
    last_idx = _valid_index(state.get("last_idx"))
    idx = _pick_random_index(exclude=last_idx)
    _write_state(state_path, {"pending_idx": idx, "last_idx": idx})
    return STATUS_PAIRS[idx][0]


def consume_startup_message(state_path: Path = DEFAULT_STATE_PATH) -> str:
    """Return the paired start phrase from the last shutdown, or a random one."""
    state = _read_state(state_path)
    pending_idx = _valid_index(state.get("pending_idx"))
    last_idx = _valid_index(state.get("last_idx"))

    if pending_idx is not None:
        _write_state(state_path, {"pending_idx": None, "last_idx": pending_idx})
        return STATUS_PAIRS[pending_idx][1]

    idx = _pick_random_index(exclude=last_idx)
    _write_state(state_path, {"pending_idx": None, "last_idx": idx})
    return STATUS_PAIRS[idx][1]
