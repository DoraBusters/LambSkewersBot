"""Command doubles for the migration runbook's shell examples."""

import json
import os
import shutil
import subprocess
import sys
from pathlib import Path


class CommandError(ValueError):
    pass


def require(condition, message):
    if not condition:
        raise CommandError(message)


def backup_directory():
    return Path(os.environ["TASK_BACKUP_DIR"])


def require_previous_image(image):
    require(image == os.environ["TASK_PREVIOUS_IMAGE"], "Expected the previous image digest")


def snapshot_path(value):
    path = Path(value)
    require(
        path.is_absolute() and path.name.startswith("bot-migration-") and path.suffix == ".db",
        "Expected a temporary database snapshot path",
    )
    return path


def run_python(code, container_path, host_path):
    code = code.replace(container_path, str(host_path))
    return subprocess.run([sys.executable, "-c", code], check=False).returncode


def run_docker(args):
    with Path(os.environ["TASK_EVENTS"]).open("a") as stream:
        stream.write(json.dumps(args) + "\n")
    failure = os.environ["TASK_FAILURE"]

    match args:
        case ["inspect", "sungsimdangbot", "--format", "{{.Config.Image}}"]:
            if failure == "inspect":
                return 1
            print(os.environ["TASK_CURRENT_IMAGE"])
            return 0
        case ["exec", "sungsimdangbot", "python", "-c", code]:
            if failure == "snapshot":
                return 1
            return run_python(code, "/app/data/bot.db", os.environ["TASK_DB_SOURCE"])
        case ["exec", "sungsimdangbot", "rm", "-f", "--", path]:
            snapshot_path(path).unlink(missing_ok=True)
            return 0
        case ["cp", source, target]:
            require(source.startswith("sungsimdangbot:/"), "Expected a snapshot from sungsimdangbot")
            require(Path(target).name == "bot.db", "Expected a bot.db backup destination")
            if failure == "copy":
                return 1
            shutil.copyfile(snapshot_path(source.split(":", 1)[1]), target)
            return 0
        case ["pull", image]:
            require_previous_image(image)
            return 1 if failure == "pull" else 0
        case [
            "run",
            "--rm",
            "--network",
            "none",
            "--user",
            user,
            "--mount",
            mount,
            "--entrypoint",
            "python",
            image,
            "-c",
            code,
        ]:
            require_previous_image(image)
            require(user == f"{os.getuid()}:{os.getgid()}", "Expected the host user's UID and GID")
            snapshot = backup_directory() / "bot.db"
            require(
                mount == f"type=bind,src={snapshot},dst=/backup.db,readonly",
                "Expected a read-only snapshot bind mount",
            )
            return run_python(code, "/backup.db", snapshot)
        case ["compose", "--env-file", environment, "--file", compose, "config", "--quiet"]:
            require(environment == str(backup_directory() / ".deploy.env"), "Expected the backup environment file")
            require(compose == str(backup_directory() / "docker-compose.yml"), "Expected the backup Compose file")
            return 1 if failure == "compose_config" else 0
        case ["compose", "--env-file", ".deploy.env", "stop", "bot"]:
            return 0
        case ["compose", "--env-file", ".deploy.env", "up", "-d"]:
            reference = Path(".deploy.env").read_text().strip().removeprefix("BOT_IMAGE=")
            require_previous_image(os.environ.get("BOT_IMAGE", reference))
            return 0
        case ["compose", "--env-file", ".deploy.env", "ps"]:
            return 0
        case ["compose", "--env-file", ".deploy.env", "logs", "--tail", "100", "bot"]:
            return 0
        case _:
            raise CommandError("Unsupported Docker command or arguments")


def run_copy(args):
    if os.environ["TASK_FAILURE"] == "restore_copy":
        return 1
    return subprocess.run([os.environ["TASK_REAL_CP"], *args], check=False).returncode


def main():
    try:
        match sys.argv[1:]:
            case ["docker", *args]:
                return run_docker(args)
            case ["cp", *args]:
                return run_copy(args)
            case _:
                raise CommandError("Unsupported test command")
    except CommandError as error:
        print(error, file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
