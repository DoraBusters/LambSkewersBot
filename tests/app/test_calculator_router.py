import threading

import pytest

from app.routers import calculator
from resources import strings
from tests.app.recording_bot import feed
from tests.app.updates import message_update

pytestmark = pytest.mark.asyncio


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("/calc 1+2*3", "7"),
        ("/calc@stub_test_bot 1/2", "0.5"),
        ("/calc 1/0", strings.calc_division_by_zero_error_msg),
        ("/calc 1+", strings.calc_syntax_error_msg),
        ("/calc 10^1000", strings.calc_limit_error_msg),
    ],
)
async def test_calculator_replies(text, expected):
    (sent,) = await feed(message_update(text, thread_id=3))
    assert (sent.chat_id, sent.text) == (42, expected)
    assert sent.reply_parameters.message_id == 10
    assert sent.message_thread_id is None


@pytest.mark.parametrize("text", ["/calc", "/calc@stub_test_bot  \t"])
async def test_empty_calculator_is_silent(text):
    assert await feed(message_update(text)) == []


async def test_calculation_runs_off_loop_with_original_expression(monkeypatch):
    calls = []

    def operation(expression):
        calls.append((threading.get_ident(), expression))
        return 7

    monkeypatch.setattr(calculator.calculator, "operation", operation)
    (sent,) = await feed(message_update("/calc@stub_test_bot  3 + 4"))
    assert sent.text == "7"
    (call,) = calls
    assert call[0] != threading.get_ident()
    assert call[1] == "  3 + 4"
