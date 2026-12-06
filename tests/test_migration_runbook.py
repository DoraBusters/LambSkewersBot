import json
import os
import re
import shutil
import sqlite3
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path

import pytest

RUNBOOK = Path(__file__).resolve().parents[1] / "docs" / "organization-migration.md"
OLD_IMAGE = "ghcr.io/kry-p/sungsimdangbot@sha256:" + "a" * 64
NEW_IMAGE = "ghcr.io/dorabusters/lambskewersbot@sha256:" + "b" * 64


def _runbook_command(section):
    text = RUNBOOK.read_text(encoding="utf-8").split(f"## {section}.", 1)[1].split("\n## ", 1)[0]
    return re.search(r"```bash\n(.*?)```", text, re.DOTALL).group(1)


def _create_database(path, value):
    connection = sqlite3.connect(path)
    try:
        connection.execute("CREATE TABLE settings (value TEXT)")
        connection.execute("INSERT INTO settings VALUES (?)", (value,))
        connection.commit()
    finally:
        connection.close()


@dataclass
class DeploymentHarness:
    root: Path
    deployment: Path
    backup: Path
    fake_bin: Path

    def run(self, section, *, failure="", backup=None):
        command = _runbook_command(section).replace('"$HOME/sungsimdangbot"', '"$TASK_DEPLOYMENT_DIR"')
        environment = dict(
            os.environ,
            PATH=str(self.fake_bin) + os.pathsep + os.environ["PATH"],
            TASK_DEPLOYMENT_DIR=str(self.deployment),
            TASK_EVENTS=str(self.root / "events.jsonl"),
            TASK_DB_SOURCE=str(self.deployment / "data" / "bot.db"),
            TASK_FAILURE=failure,
            backup_dir=str(self.backup) if backup is None else backup,
        )
        return subprocess.run(["bash", "-c", command], env=environment, capture_output=True, text=True, check=False)

    @property
    def commands(self):
        path = self.root / "events.jsonl"
        return [json.loads(line) for line in path.read_text().splitlines()] if path.exists() else []


@pytest.fixture
def deployment(tmp_path):
    project = tmp_path / "deployment with spaces"
    project.mkdir()
    (project / "data").mkdir()
    _create_database(project / "data" / "bot.db", "current data")
    (project / ".env").write_text("BOT_TOKEN=synthetic-current-value\n")
    (project / ".deploy.env").write_text(f"BOT_IMAGE={NEW_IMAGE}\n")
    (project / "docker-compose.yml").write_text("services:\n  bot:\n    image: ${BOT_IMAGE}\n")

    backup = tmp_path / "completed backup"
    backup.mkdir()
    (backup / ".env").write_text("BOT_TOKEN=synthetic-previous-value\n")
    (backup / ".deploy.env").write_text(f"BOT_IMAGE={OLD_IMAGE}\n")
    shutil.copyfile(project / "docker-compose.yml", backup / "docker-compose.yml")
    (backup / "running-image.txt").write_text(OLD_IMAGE + "\n")
    _create_database(backup / "bot.db", "previous data")
    (backup / ".complete").touch()

    fake_bin = tmp_path / "bin"
    fake_bin.mkdir()
    docker = fake_bin / "docker"
    docker.write_text(
        f"#!{sys.executable}\n"
        + """import json
import os
from pathlib import Path
import shutil
import subprocess
import sys

args = sys.argv[1:]
with Path(os.environ["TASK_EVENTS"]).open("a") as stream:
    stream.write(json.dumps(args) + "\\n")
failure = os.environ["TASK_FAILURE"]
if args[0] == "inspect":
    if failure == "inspect":
        sys.exit(1)
    print("recorded-running-image")
elif args[0] == "exec" and args[2] == "python":
    if failure == "snapshot":
        sys.exit(1)
    code = args[-1].replace("/app/data/bot.db", os.environ["TASK_DB_SOURCE"])
    sys.exit(subprocess.run([sys.executable, "-c", code]).returncode)
elif args[0] == "exec" and args[2] == "rm":
    Path(args[-1]).unlink(missing_ok=True)
elif args[0] == "cp":
    if failure == "copy":
        sys.exit(1)
    shutil.copyfile(args[1].split(":", 1)[1], args[2])
elif args[0] == "pull" and failure == "pull":
    sys.exit(1)
elif args[0] == "run":
    mount = args[args.index("--mount") + 1]
    source = next(field[4:] for field in mount.split(",") if field.startswith("src="))
    code = args[-1].replace("/backup.db", source)
    sys.exit(subprocess.run([sys.executable, "-c", code]).returncode)
elif args[0] == "compose" and "config" in args and failure == "compose_config":
    sys.exit(1)
"""
    )
    docker.chmod(0o755)
    copy = fake_bin / "cp"
    copy.write_text(
        f"#!{sys.executable}\n"
        "import os\nimport sys\n"
        "if os.environ['TASK_FAILURE'] == 'restore_copy':\n    sys.exit(1)\n"
        f"os.execv({shutil.which('cp')!r}, ['cp', *sys.argv[1:]])\n"
    )
    copy.chmod(0o755)
    return DeploymentHarness(tmp_path, project, backup, fake_bin)


@pytest.mark.parametrize("failure", ["snapshot", "copy", "inspect", "restore_copy"])
def test_backup_failure_never_marks_backup_complete(deployment, failure):
    result = deployment.run(4, failure=failure)

    assert result.returncode != 0
    assert "Backup directory:" not in result.stdout
    assert not list((deployment.deployment / "backups").glob("*/.complete"))
    assert not any("stop" in command or "up" in command for command in deployment.commands)
    snapshots = [command[1].split(":", 1)[1] for command in deployment.commands if command[0] == "cp"]
    assert all(not Path(snapshot).exists() for snapshot in snapshots)


def test_backup_rejects_missing_configuration_before_docker_calls(deployment):
    (deployment.deployment / ".env").unlink()

    result = deployment.run(4)

    assert result.returncode != 0
    assert "Backup directory:" not in result.stdout
    assert deployment.commands == []


def test_backup_marks_complete_only_after_creating_valid_snapshot(deployment):
    result = deployment.run(4)

    assert result.returncode == 0, result.stderr
    backup = Path(result.stdout.split("Backup directory: ", 1)[1].strip())
    assert (backup / ".complete").is_file()
    assert (backup / ".deploy.env").read_text() == f"BOT_IMAGE={NEW_IMAGE}\n"
    connection = sqlite3.connect(backup / "bot.db")
    try:
        assert connection.execute("PRAGMA integrity_check").fetchall() == [("ok",)]
        assert connection.execute("SELECT value FROM settings").fetchone() == ("current data",)
    finally:
        connection.close()
    assert (backup / "bot.db").stat().st_mode & 0o777 == 0o600


@pytest.mark.parametrize(
    "path", [".complete", ".env", ".deploy.env", "docker-compose.yml", "running-image.txt", "bot.db"]
)
def test_rollback_rejects_incomplete_backup_before_docker_calls(deployment, path):
    (deployment.backup / path).unlink()

    result = deployment.run(6)

    assert result.returncode != 0
    assert deployment.commands == []
    assert NEW_IMAGE in (deployment.deployment / ".deploy.env").read_text()


@pytest.mark.parametrize("backup", ["", "relative-backup", "/nonexistent/migration-backup"])
def test_rollback_rejects_unset_or_invalid_backup_path(deployment, backup):
    result = deployment.run(6, backup=backup)

    assert result.returncode != 0
    assert deployment.commands == []


def test_rollback_rejects_unpinned_image(deployment):
    (deployment.backup / ".deploy.env").write_text("BOT_IMAGE=ghcr.io/kry-p/sungsimdangbot:latest\n")

    result = deployment.run(6)

    assert result.returncode != 0
    assert deployment.commands == []


@pytest.mark.parametrize("failure", ["compose_config", "pull"])
def test_rollback_preflight_failure_preserves_running_deployment(deployment, failure):
    result = deployment.run(6, failure=failure)

    assert result.returncode != 0
    assert not any("stop" in command or "up" in command for command in deployment.commands)
    assert NEW_IMAGE in (deployment.deployment / ".deploy.env").read_text()


def test_rollback_rejects_corrupt_database_before_stopping_bot(deployment):
    (deployment.backup / "bot.db").write_text("corrupt database")

    result = deployment.run(6)

    assert result.returncode != 0
    assert not any("stop" in command or "up" in command for command in deployment.commands)
    assert NEW_IMAGE in (deployment.deployment / ".deploy.env").read_text()


def test_rollback_copy_failure_never_restarts_current_image(deployment):
    result = deployment.run(6, failure="restore_copy")

    assert result.returncode != 0
    assert any("stop" in command for command in deployment.commands)
    assert not any("up" in command for command in deployment.commands)
    assert NEW_IMAGE in (deployment.deployment / ".deploy.env").read_text()


def test_rollback_validates_and_pulls_before_restoring_configuration(deployment):
    result = deployment.run(6)

    assert result.returncode == 0, result.stderr
    commands = deployment.commands
    pull = next(index for index, command in enumerate(commands) if command[0] == "pull")
    validate = next(index for index, command in enumerate(commands) if command[0] == "run")
    stop = next(index for index, command in enumerate(commands) if "stop" in command)
    start = next(index for index, command in enumerate(commands) if "up" in command)
    assert pull < validate < stop < start
    assert commands[pull] == ["pull", OLD_IMAGE]
    assert (deployment.deployment / ".deploy.env").read_text() == f"BOT_IMAGE={OLD_IMAGE}\n"
    assert (deployment.deployment / ".env").read_text() == "BOT_TOKEN=synthetic-previous-value\n"
    connection = sqlite3.connect(deployment.deployment / "data" / "bot.db")
    try:
        assert connection.execute("SELECT value FROM settings").fetchone() == ("current data",)
    finally:
        connection.close()
