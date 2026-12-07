"""Load the packaged team definitions from the same JSON format as custom teams."""
from pathlib import Path

from .types import Team


BUILTIN_TEAMS_ROOT = Path(__file__).resolve().parents[1] / "resources" / "teams"


def load_team(path: Path) -> Team:
    return Team.model_validate_json(path.read_text(encoding="utf-8"))


def standard_team() -> Team:
    return load_team(BUILTIN_TEAMS_ROOT / "standard.json")


def requirements_engineering_team() -> Team:
    return load_team(BUILTIN_TEAMS_ROOT / "requirements-engineering.json")


def systems_architecture_team() -> Team:
    return load_team(BUILTIN_TEAMS_ROOT / "systems-architecture.json")


def technical_communications_team() -> Team:
    return load_team(BUILTIN_TEAMS_ROOT / "technical-communications.json")
