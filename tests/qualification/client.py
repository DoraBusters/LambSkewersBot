"""Mock Telegram client: builds user-side updates and pushes them to the stub server."""

import time
from dataclasses import dataclass

from tests.qualification.stub_telegram import BOT_ID, BOT_USERNAME, ApiCall, StubTelegramServer


@dataclass(frozen=True)
class FakeUser:
    id: int = 4242
    first_name: str = "Tester"
    language_code: str = "ko"

    def to_dict(self) -> dict:
        return {"id": self.id, "is_bot": False, "first_name": self.first_name, "language_code": self.language_code}


@dataclass(frozen=True)
class FakeChat:
    id: int = 4242
    type: str = "private"
    title: str | None = None

    def to_dict(self) -> dict:
        data = {"id": self.id, "type": self.type}
        if self.title:
            data["title"] = self.title
        else:
            data["first_name"] = "Tester"
        return data


def _command_entities(text: str) -> list[dict]:
    if not text.startswith("/"):
        return []
    length = len(text.split(maxsplit=1)[0])
    return [{"type": "bot_command", "offset": 0, "length": length}]


class MockClient:
    """A user talking to the bot in one chat."""

    def __init__(self, server: StubTelegramServer, user: FakeUser | None = None, chat: FakeChat | None = None):
        self.server = server
        self.user = user or FakeUser()
        self.chat = chat or FakeChat(id=self.user.id)

    # --- message builders ---

    def _message(self, **fields) -> dict:
        return {
            "message_id": self.server.next_user_message_id(),
            "date": int(time.time()),
            "chat": self.chat.to_dict(),
            "from": self.user.to_dict(),
            **fields,
        }

    def text_message(self, text: str, reply_to: dict | None = None) -> dict:
        fields = {"text": text}
        entities = _command_entities(text)
        if entities:
            fields["entities"] = entities
        if reply_to is not None:
            fields["reply_to_message"] = reply_to
        return self._message(**fields)

    def photo_message(self, file_id: str, caption: str | None = None, reply_to: dict | None = None) -> dict:
        fields = {"photo": [{"file_id": file_id, "file_unique_id": file_id, "width": 90, "height": 90}]}
        if caption is not None:
            fields["caption"] = caption
            entities = _command_entities(caption)
            if entities:
                fields["caption_entities"] = entities
        if reply_to is not None:
            fields["reply_to_message"] = reply_to
        return self._message(**fields)

    def location_message(self, latitude: float, longitude: float) -> dict:
        return self._message(location={"latitude": latitude, "longitude": longitude})

    def bot_message(self, text: str, message_id: int = 999) -> dict:
        """A message previously sent by the bot in this chat (reply_to_message / callback origin)."""
        return {
            "message_id": message_id,
            "date": int(time.time()),
            "chat": self.chat.to_dict(),
            "from": {"id": BOT_ID, "is_bot": True, "first_name": "Stub", "username": BOT_USERNAME},
            "text": text,
        }

    def from_sent(self, call: ApiCall) -> dict:
        """Turn a recorded bot send into the message object Telegram would show users."""
        result = dict(call.result)
        result["from"] = {"id": BOT_ID, "is_bot": True, "first_name": "Stub", "username": BOT_USERNAME}
        result["chat"] = self.chat.to_dict()
        result.pop("reply_markup", None)
        return result

    # --- sending (push to stub update queue) ---

    def send_text(self, text: str, reply_to: dict | None = None) -> dict:
        message = self.text_message(text, reply_to)
        self.server.push_update({"message": message})
        return message

    def send_photo(
        self, file_id: str, content: bytes, caption: str | None = None, reply_to: dict | None = None
    ) -> dict:
        self.server.add_file(file_id, content)
        message = self.photo_message(file_id, caption, reply_to)
        self.server.push_update({"message": message})
        return message

    def send_location(self, latitude: float, longitude: float) -> dict:
        message = self.location_message(latitude, longitude)
        self.server.push_update({"message": message})
        return message

    def press_button(self, data: str, origin: dict | None = None) -> dict:
        callback = {
            "id": self.server.next_callback_id(),
            "from": self.user.to_dict(),
            "chat_instance": str(self.chat.id),
            "message": origin or self.bot_message("menu"),
            "data": data,
        }
        self.server.push_update({"callback_query": callback})
        return callback
