import telebot

from app.legacy.bridge import to_telebot_update
from tests.app.updates import callback_update, message_update


def test_text_command_message_keeps_fields():
    entities = [{"type": "bot_command", "offset": 0, "length": 5}]
    converted = to_telebot_update(message_update("/ping", entities=entities, update_id=7))

    assert isinstance(converted, telebot.types.Update)
    assert converted.update_id == 7
    message = converted.message
    assert message.content_type == "text"
    assert message.text == "/ping"
    assert message.message_id == 10
    assert message.chat.id == 42
    assert message.chat.type == "private"
    assert message.from_user.id == 42
    assert message.from_user.language_code == "ko"
    assert message.entities[0].type == "bot_command"
    assert message.entities[0].length == 5


def test_photo_with_caption():
    message = to_telebot_update(message_update(caption="/ask what is this", photo=True)).message

    assert message.content_type == "photo"
    assert message.caption == "/ask what is this"
    assert message.photo[0].file_id == "photo-1"
    assert message.text is None


def test_reply_to_message_is_kept():
    reply_to = {
        "message_id": 5,
        "date": 1765000000,
        "chat": {"id": 42, "type": "private"},
        "from": {"id": 1000, "is_bot": True, "first_name": "Stub", "username": "stub_test_bot"},
        "text": "검색어를 입력해 주세요",
    }
    message = to_telebot_update(message_update("고양이", reply_to=reply_to)).message

    assert message.reply_to_message.message_id == 5
    assert message.reply_to_message.from_user.is_bot is True
    assert message.reply_to_message.text == "검색어를 입력해 주세요"


def test_callback_query_keeps_data_and_origin_message():
    call = to_telebot_update(callback_update("laftel_menu:search")).callback_query

    assert call.id == "cb-1"
    assert call.data == "laftel_menu:search"
    assert call.from_user.id == 42
    assert call.message.message_id == 99
    assert call.message.chat.id == 42
    assert call.message.reply_markup.keyboard[0][0].callback_data == "laftel_menu:search"


def test_message_date_stays_unix_timestamp():
    # aiogram parses dates into datetime; the legacy side expects the raw int back.
    assert to_telebot_update(message_update("hi")).message.date == 1765000000
