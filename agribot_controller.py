from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable


PACKAGE_ROOT = Path(__file__).resolve().parent


class AgribotController:
    def __init__(
        self,
        config_path: Path | str = PACKAGE_ROOT / "agribot_config.json",
        *,
        event_logger: Callable[..., str] | None = None,
    ) -> None:
        self.config = json.loads(Path(config_path).read_text(encoding="utf-8"))
        self.event_logger = event_logger

    def status(self) -> dict[str, Any]:
        return {
            "enabled": bool(self.config.get("enabled", False)),
            "mode": str(self.config.get("mode", "monitor_only")),
            "allowed_actions": list(self.config.get("allowed_actions", [])),
            "prohibited_actions": list(self.config.get("prohibited_actions", [])),
            "automatic_treatment": False,
        }

    def request(self, action: str, *, inspection_id: str | None = None) -> dict[str, Any]:
        action = action.strip()
        allowed = set(self.config.get("allowed_actions", []))
        prohibited = set(self.config.get("prohibited_actions", []))
        if action in prohibited or action not in allowed:
            status = "rejected"
            message = "Action is not permitted by the research safety configuration."
        elif not self.config.get("enabled", False):
            status = "logged_monitor_only"
            message = "Request logged; no actuator hardware is enabled."
        else:
            status = "logged_monitor_only"
            message = "Hardware driver is not configured; request was logged only."
        event = {
            "created_at_utc": datetime.now(timezone.utc).isoformat(timespec="seconds"),
            "inspection_id": inspection_id,
            "action": action,
            "status": status,
            "message": message,
        }
        if self.event_logger:
            self.event_logger(**event)
        return event

