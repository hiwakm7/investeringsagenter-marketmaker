"""Läser config.toml och gör den åtkomlig för alla agenter."""
from __future__ import annotations

import tomllib
from pathlib import Path
from typing import Any

PROJECT_ROOT = Path(__file__).resolve().parent.parent
DEFAULT_CONFIG = PROJECT_ROOT / "config" / "config.toml"


class Config(dict):
    """Ett dict med hjälpmetod för nästlade nycklar: cfg.get_path("risk.max_position_pct")."""

    def get_path(self, dotted: str, default: Any = None) -> Any:
        node: Any = self
        for part in dotted.split("."):
            if not isinstance(node, dict) or part not in node:
                return default
            node = node[part]
        return node

    def secret(self, dotted_env_name: str, default: str = "") -> str:
        """Läser en hemlighet från miljövariabeln vars NAMN står i config (t.ex. macro.fred.api_key_env)."""
        import os
        name = self.get_path(dotted_env_name)
        return os.environ.get(name, default) if name else default

    def user_agent(self) -> str:
        import os
        ua = self.get_path("general.user_agent", "investeringsagenter/1.0")
        contact = os.environ.get(self.get_path("general.contact_env", "SEC_CONTACT_EMAIL"), "")
        return f"{ua} {contact}".strip()

    def path(self, dotted: str) -> Path:
        """Returnerar en sökväg relativt projektroten och skapar katalogen vid behov."""
        p = Path(self.get_path(dotted))
        if not p.is_absolute():
            p = PROJECT_ROOT / p
        return p


# Demoläget får aldrig röra den riktiga databasen, rapporterna eller loggen
DEMO_PATHS = {"db_path": "data/demo.db", "reports_dir": "reports_demo", "log_dir": "logs_demo"}


def load_config(path: str | Path | None = None, demo: bool | None = None) -> Config:
    path = Path(path) if path else DEFAULT_CONFIG
    with open(path, "rb") as f:
        cfg = Config(tomllib.load(f))
    if demo is not None:
        cfg.setdefault("general", {})["demo_mode"] = demo
    if cfg.get_path("general.demo_mode", False):
        cfg.setdefault("general", {}).update(DEMO_PATHS)
    return cfg
