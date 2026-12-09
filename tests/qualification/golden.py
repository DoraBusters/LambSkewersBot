"""Golden send records: canonical form of what the bot sent per scenario.

Canonicalization removes differences that are only about how a client library
encodes a request (pyTelegramBotAPI vs aiogram), so a recording taken from the
current bot can be compared with the aiogram implementation.
"""

import json
from pathlib import Path

GOLDEN_DIR = Path(__file__).parent / "golden"


def _scalar(value):
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, bytes):
        return f"<bytes:{len(value)}>"
    if value is None:
        return None
    return str(value)


def _normalize(value):
    if isinstance(value, dict):
        return {key: _normalize(item) for key, item in value.items() if item is not None}
    if isinstance(value, list):
        return [_normalize(item) for item in value]
    return _scalar(value)


def canonical_params(params: dict) -> dict:
    result = _normalize(params)

    reply = result.pop("reply_parameters", None)
    if isinstance(reply, dict) and "message_id" in reply:
        result["reply_to_message_id"] = reply["message_id"]
    result.pop("allow_sending_without_reply", None)

    preview = result.pop("link_preview_options", None)
    if isinstance(preview, dict) and preview.get("is_disabled") == "true":
        result["disable_web_page_preview"] = "true"

    return dict(sorted(result.items()))


def canonical_calls(calls) -> list[dict]:
    return [{"method": call.method, "params": canonical_params(call.params)} for call in calls]


def golden_path(name: str) -> Path:
    return GOLDEN_DIR / f"{name}.json"


def load(name: str) -> dict:
    path = golden_path(name)
    if not path.exists():
        return {}
    return json.loads(path.read_text(encoding="utf-8"))


def save(name: str, data: dict):
    GOLDEN_DIR.mkdir(exist_ok=True)
    text = json.dumps(dict(sorted(data.items())), ensure_ascii=False, indent=2) + "\n"
    golden_path(name).write_text(text, encoding="utf-8")
