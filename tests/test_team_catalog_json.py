"""The team catalog uses JSON definitions at every scope."""
import pytest

from agilecode.adapters.store import ProjectStore
from agilecode.application.services.configuration import Configuration
from agilecode.core.defaults import (
    BUILTIN_TEAMS_ROOT, load_team, standard_team, requirements_engineering_team,
    systems_architecture_team, technical_communications_team,
)
from agilecode.core.types import Team


@pytest.mark.parametrize("factory,identity", [
    (standard_team, "standard"),
    (requirements_engineering_team, "requirements-engineering"),
    (systems_architecture_team, "systems-architecture"),
    (technical_communications_team, "technical-communications"),
])
def test_builtin_team_is_a_packaged_json_definition(factory, identity):
    expected = load_team(BUILTIN_TEAMS_ROOT / f"{identity}.json")
    assert expected.id == identity
    assert factory() == expected
    assert factory() is not factory()


async def test_global_and_project_teams_share_the_file_format(tmp_path):
    global_root = tmp_path / "global"
    storage = tmp_path / "project" / ".agilecode"
    store = ProjectStore(storage / "agilecode.db")
    await store.open()
    try:
        config = Configuration(global_root, store)
        global_team = standard_team().model_copy(update={"id": "custom", "name": "Global"})
        project_team = global_team.model_copy(update={"name": "Project"})

        assert await config.save_team(global_team, "global") == "global:custom"
        assert await config.save_team(project_team, "project") == "project:custom"
        assert load_team(global_root / "teams" / "custom.json") == global_team
        assert load_team(storage / "teams" / "custom.json") == project_team
        assert await store.query("SELECT * FROM teams") == []

        reopened = Configuration(global_root, store)
        assert await reopened.get_team("global:custom") == global_team
        assert await reopened.get_team("project:custom") == project_team

        # Private definitions can be installed as files without an application
        # installation, import command, or database write.
        private = project_team.model_copy(update={"id": "private-team"})
        (global_root / "teams" / "private-team.json").write_text(
            private.model_dump_json(), encoding="utf-8")
        assert await reopened.get_team("global:private-team") == private

        changed = project_team.model_copy(update={"name": "Edited project team"})
        await reopened.save_team(changed, "project")
        assert Team.model_validate_json(
            (storage / "teams" / "custom.json").read_text(encoding="utf-8")) == changed
        assert await reopened.get_team("global:custom") == global_team
    finally:
        await store.close()
