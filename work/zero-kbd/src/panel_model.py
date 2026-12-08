from __future__ import annotations

from dataclasses import dataclass

MENU = (
    "SAFE",
    "WIN BOOT",
    "UBU BOOT",
    "RUNTIME",
    "NET DRIVER",
    "NET WIN",
    "NET LINUX",
    "STATUS",
    "POWER",
)
PROFILE_ACTIONS = {
    "SAFE": "safe",
    "WIN BOOT": "boot-windows",
    "UBU BOOT": "boot-ubuntu",
    "RUNTIME": "runtime",
    "NET DRIVER": "net-driver",
    "NET WIN": "net-windows",
    "NET LINUX": "net-linux",
}


def action_for_menu(label: str) -> str:
    return PROFILE_ACTIONS[label]


@dataclass
class PanelModel:
    page: str = "status"
    index: int = 0
    pending_action: str | None = None

    @property
    def selected(self) -> str:
        return MENU[self.index]

    def _confirm(self, action: str) -> None:
        self.pending_action = action
        self.page = "confirm"

    def handle(self, key: str, held_ms: int = 0) -> str | None:
        if key == "key3" and held_ms >= 1500:
            self.page = "status"
            self.pending_action = None
            return "emergency_stop"
        if key == "key2" and held_ms >= 1500 and self.page == "confirm" and self.pending_action:
            action = self.pending_action
            self.pending_action = None
            self.page = "status"
            return f"execute:{action}"
        if key == "up":
            if self.page != "confirm":
                self.page = "menu"
                self.index = (self.index - 1) % len(MENU)
        elif key == "down":
            if self.page != "confirm":
                self.page = "menu"
                self.index = (self.index + 1) % len(MENU)
        elif key in {"key1", "key3"}:
            self.page = "status"
            self.pending_action = None
            return "cancel"
        elif key in {"press", "key2"}:
            if self.page == "menu":
                if self.selected == "SAFE":
                    self.page = "status"
                    return "execute:safe"
                if self.selected in PROFILE_ACTIONS:
                    self._confirm(action_for_menu(self.selected))
                elif self.selected == "STATUS":
                    self.page = "status"
                elif self.selected == "POWER":
                    self.page = "status"
                    return "select:POWER"
        return None
