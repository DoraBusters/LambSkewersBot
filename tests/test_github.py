from types import SimpleNamespace
from unittest.mock import Mock

import pytest
from pydantic import ValidationError
from requests import HTTPError, Response

from modules.api_models import GitHubRepositoryResponse
from modules.database import GitHubRepository
from modules.github import (
    GitHubService,
    PrivateRepositoryError,
    RepositoryAlreadyRegisteredError,
    fetch_public_repository,
    parse_repository_address,
    register_repository,
)
from resources import strings


@pytest.mark.parametrize(
    "repository_address",
    ["example/project.py", "https://github.com/example/project.py", "https://github.com/example/project.py/"],
)
def test_parse_repository_address(repository_address):
    assert parse_repository_address(repository_address) == ("example", "project.py")


@pytest.mark.parametrize(
    "repository_address",
    [
        "example",
        "example/..",
        "example/my project",
        "http://github.com/example/project",
        "https://example.com/example/project",
        "https://github.com@example.com/example/project",
        "https://github.com/example/project/pull/1",
    ],
)
def test_parse_repository_address_rejects_invalid_input(repository_address):
    with pytest.raises(ValueError):
        parse_repository_address(repository_address)


def test_fetch_public_repository_returns_github_metadata(monkeypatch):
    response = Mock(spec=Response)
    response.content = b'{"id":12345,"full_name":"Example/Project","private":false}'
    get = Mock(return_value=response)
    monkeypatch.setattr("modules.github.requests.get", get)

    repository = fetch_public_repository("example", "project")

    assert repository.id == 12345
    assert repository.full_name == "Example/Project"
    get.assert_called_once_with(
        "https://api.github.com/repos/example/project",
        headers={"Accept": "application/vnd.github+json"},
        timeout=10,
    )
    response.raise_for_status.assert_called_once_with()


@pytest.mark.parametrize(
    ("status_code", "content", "error"),
    [
        (200, b'{"id":12345,"full_name":"example/project","private":true}', PrivateRepositoryError),
        (200, b'{"id":12345,"full_name":"example/project"}', ValidationError),
        (404, b'{"message":"Not Found"}', HTTPError),
    ],
)
def test_fetch_public_repository_rejects_unusable_responses(monkeypatch, status_code, content, error):
    response = Response()
    response.status_code = status_code
    response._content = content
    monkeypatch.setattr("modules.github.requests.get", Mock(return_value=response))

    with pytest.raises(error):
        fetch_public_repository("example", "project")


def test_github_add_stores_repository_and_replies_in_current_chat(monkeypatch):
    response = Response()
    response.status_code = 200
    response._content = b'{"id":12345,"full_name":"Example/Project","private":false}'
    monkeypatch.setattr("modules.github.requests.get", Mock(return_value=response))
    bot = Mock()
    message = SimpleNamespace(
        text="/github@ExampleBot add 양꼬치 봇 https://github.com/example/project", chat=Mock(id=-1001)
    )

    GitHubService(bot).handle_command(message)

    repository = GitHubRepository.get(GitHubRepository.chat_id == -1001)
    assert (repository.repository_alias, repository.github_repo_id, repository.full_name) == (
        "양꼬치 봇",
        12345,
        "Example/Project",
    )
    bot.reply_to.assert_called_once_with(message, strings.github_registered_msg.format("양꼬치 봇", "Example/Project"))


def test_register_repository_scopes_duplicate_aliases_and_ids_to_chat(monkeypatch):
    def fetch_repository(owner, repo):
        github_repo_id = 12345 if repo.lower() == "project" else 67890
        return GitHubRepositoryResponse(id=github_repo_id, full_name=f"{owner}/{repo}", private=False)

    monkeypatch.setattr("modules.github.fetch_public_repository", fetch_repository)

    register_repository(-1001, "양꼬치봇 example/project")
    with pytest.raises(RepositoryAlreadyRegisteredError):
        register_repository(-1001, "양꼬치봇 example/other")
    with pytest.raises(RepositoryAlreadyRegisteredError):
        register_repository(-1001, "다른 별칭 example/Project")
    register_repository(-1002, "양꼬치봇 example/project")

    assert GitHubRepository.select().count() == 2


def test_github_add_does_not_store_a_missing_repository(monkeypatch):
    response = Response()
    response.status_code = 404
    monkeypatch.setattr("modules.github.requests.get", Mock(return_value=response))
    bot = Mock()
    message = SimpleNamespace(text="/github add 양꼬치봇 example/project", chat=Mock(id=-1001))

    GitHubService(bot).handle_command(message)

    assert GitHubRepository.select().count() == 0
    bot.reply_to.assert_called_once_with(message, strings.github_not_found_error_msg)
