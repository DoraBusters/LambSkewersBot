"""Bot API update payloads shared by app unit tests."""

from aiogram.types import Update

USER = {"id": 42, "is_bot": False, "first_name": "Tester", "language_code": "ko"}
CHAT = {"id": 42, "type": "private", "first_name": "Tester"}


def message_update(
    text=None, *, caption=None, photo=False, reply_to=None, entities=None, chat=CHAT, thread_id=None, update_id=1
) -> Update:
    message = {"message_id": 10, "date": 1765000000, "chat": chat, "from": USER}
    if thread_id is not None:
        message.update(message_thread_id=thread_id, is_topic_message=True)
    if text is not None:
        message["text"] = text
    if caption is not None:
        message["caption"] = caption
    if photo:
        message["photo"] = [{"file_id": "photo-1", "file_unique_id": "u1", "width": 90, "height": 90}]
    if reply_to is not None:
        message["reply_to_message"] = reply_to
    if entities is not None:
        message["entities"] = entities
    return Update.model_validate({"update_id": update_id, "message": message})


def callback_update(data, update_id=1) -> Update:
    return Update.model_validate(
        {
            "update_id": update_id,
            "callback_query": {
                "id": "cb-1",
                "from": USER,
                "chat_instance": "ci",
                "data": data,
                "message": {
                    "message_id": 99,
                    "date": 1765000000,
                    "chat": CHAT,
                    "from": {"id": 1000, "is_bot": True, "first_name": "Stub", "username": "stub_test_bot"},
                    "text": "menu",
                    "reply_markup": {"inline_keyboard": [[{"text": "A", "callback_data": data}]]},
                },
            },
        }
    )


def edited_message_update() -> Update:
    return Update.model_validate(
        {
            "update_id": 1,
            "edited_message": {
                "message_id": 10,
                "date": 1765000000,
                "edit_date": 1765000001,
                "chat": CHAT,
                "from": USER,
                "text": "/ping",
            },
        }
    )
