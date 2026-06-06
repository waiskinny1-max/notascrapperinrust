from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from .models import MissionConfig


def load_mission(path: str | Path) -> MissionConfig:
    mission_path = Path(path)
    if not mission_path.exists():
        raise FileNotFoundError(f"Mission file not found: {mission_path}")
    data: dict[str, Any] = json.loads(mission_path.read_text(encoding="utf-8"))
    return MissionConfig.from_dict(data)


def save_mission(path: str | Path, mission: MissionConfig) -> None:
    mission_path = Path(path)
    mission_path.parent.mkdir(parents=True, exist_ok=True)
    mission_path.write_text(json.dumps(mission.to_dict(), indent=2, ensure_ascii=False), encoding="utf-8")
