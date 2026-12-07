import re
from urllib.parse import urlsplit

import requests
from peewee import IntegrityError
from pydantic import ValidationError

from modules import log
from modules.api_models import GitHubRepositoryResponse
from modules.database import GitHubRepository
from resources import strings

logger = log.Logger()


class PrivateRepositoryError(ValueError):
    """The requested GitHub repository is private."""


class RepositoryAlreadyRegisteredError(ValueError):
    """The alias or repository is already registered in this chat."""


def parse_add_args(args: str) -> tuple[str, str]:
    parts = args.rsplit(maxsplit=1)

    if len(parts) != 2:
        raise ValueError("Expected an alias and a repository address")

    repository_alias, repository_address = parts
    return repository_alias, repository_address


def parse_repository_address(repository_address: str) -> tuple[str, str]:
    """Return the owner and name from a GitHub repository address."""
    if any(character.isspace() for character in repository_address):
        raise ValueError("Invalid GitHub repository address")

    repository_path = repository_address
    if "://" in repository_address:
        url = urlsplit(repository_address)
        if url.scheme != "https" or url.netloc.lower() != "github.com" or url.query or url.fragment:
            raise ValueError("Expected a GitHub HTTPS repository URL")
        repository_path = url.path.removeprefix("/").removesuffix("/")

    match = re.fullmatch(r"([A-Za-z0-9][A-Za-z0-9-]*)/([A-Za-z0-9_.-]+)", repository_path)
    if match is None or match[2] in {".", ".."}:
        raise ValueError("Expected a repository address in owner/repo format")

    return match[1], match[2]


def fetch_public_repository(owner: str, repo: str) -> GitHubRepositoryResponse:
    response = requests.get(
        f"https://api.github.com/repos/{owner}/{repo}",
        headers={"Accept": "application/vnd.github+json"},
        timeout=10,
    )
    response.raise_for_status()
    repository = GitHubRepositoryResponse.model_validate_json(response.content)
    if repository.private:
        raise PrivateRepositoryError("Only public GitHub repositories can be registered")
    return repository


def register_repository(chat_id: int, args: str) -> GitHubRepository:
    repository_alias, repository_address = parse_add_args(args)
    owner, repo = parse_repository_address(repository_address)
    repository = fetch_public_repository(owner, repo)

    try:
        return GitHubRepository.create(
            chat_id=chat_id,
            repository_alias=repository_alias,
            github_repo_id=repository.id,
            full_name=repository.full_name,
        )
    except IntegrityError as exc:
        duplicate = GitHubRepository.select().where(
            GitHubRepository.chat_id == chat_id,
            (GitHubRepository.repository_alias == repository_alias)
            | (GitHubRepository.github_repo_id == repository.id),
        )
        if duplicate.exists():
            raise RepositoryAlreadyRegisteredError from exc
        raise


class GitHubService:
    def __init__(self, bot):
        self.bot = bot

    def handle_command(self, message):
        parts = (message.text or "").split(maxsplit=2)
        if len(parts) != 3 or parts[1] != "add":
            self.bot.reply_to(message, strings.github_help_msg)
            return

        try:
            registered = register_repository(message.chat.id, parts[2])
        except RepositoryAlreadyRegisteredError:
            reply = strings.github_duplicate_error_msg
        except PrivateRepositoryError:
            reply = strings.github_private_error_msg
        except requests.HTTPError as exc:
            status = exc.response.status_code if exc.response is not None else None
            if status == 404:
                reply = strings.github_not_found_error_msg
            else:
                logger.log_error(f"GitHub repository lookup returned HTTP {status}")
                reply = strings.github_lookup_error_msg
        except (requests.RequestException, ValidationError) as exc:
            logger.log_error(f"GitHub repository lookup failed: {type(exc).__name__}")
            reply = strings.github_lookup_error_msg
        except ValueError:
            reply = strings.github_help_msg
        else:
            reply = strings.github_registered_msg.format(registered.repository_alias, registered.full_name)

        self.bot.reply_to(message, reply)
