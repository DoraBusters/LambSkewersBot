"""In-process stub of the Telegram Bot API for qualification tests.

Serves the subset of Bot API methods the bot uses, keeps an in-memory update
queue for getUpdates, and records every call so tests can compare what the bot
sent. Both pyTelegramBotAPI and aiogram can be pointed at it.
"""

import asyncio
import itertools
import json
import threading
import time
from dataclasses import dataclass, field

from aiohttp import web

BOT_ID = 100000
BOT_USERNAME = "stub_test_bot"
# Telegram-shaped fake token: pyTelegramBotAPI validates the "<id>:<secret>" format.
TOKEN = f"{BOT_ID}:STUB-token-for-qualification-tests"

# Methods that only acknowledge the request.
TRUE_METHODS = frozenset(
    {
        "answerCallbackQuery",
        "deleteMessage",
        "deleteMyCommands",
        "sendChatAction",
        "setMyCommands",
        "setWebhook",
    }
)


@dataclass
class ApiCall:
    method: str
    params: dict
    timestamp: float = field(default_factory=time.monotonic)
    result: object = None


@dataclass
class _Fault:
    status: int
    description: str
    remaining: int


def _decode_param(value):
    """Form fields arrive as strings; nested objects are JSON-encoded."""
    if not isinstance(value, str):
        return value
    if value[:1] in ("{", "["):
        try:
            return json.loads(value)
        except ValueError:
            return value
    return value


class StubTelegramServer:
    def __init__(self, long_poll_cap: float = 1.0):
        self.long_poll_cap = long_poll_cap
        self.calls: list[ApiCall] = []
        self.files: dict[str, bytes] = {}
        self.base_url = ""

        self._updates: list[dict] = []
        self._update_ids = itertools.count(1)
        self._message_ids = itertools.count(1000)
        # Ids for messages "sent by users"; kept per server so each scenario is reproducible.
        self._user_message_ids = itertools.count(1)
        self._callback_ids = itertools.count(1)
        self._last_pushed_id = 0
        self._last_delivered_id = 0
        self._last_delivery_time = 0.0
        self._allowed_updates: list[str] = []
        self._faults: dict[str, _Fault] = {}
        self._lock = threading.Lock()
        self._calls_changed = threading.Condition(self._lock)

        self._loop: asyncio.AbstractEventLoop | None = None
        self._thread: threading.Thread | None = None
        self._runner: web.AppRunner | None = None
        self._updates_event: asyncio.Event | None = None
        self._started = threading.Event()

    # --- lifecycle (runs its own event loop thread so sync and async bots can share it) ---

    def start(self):
        self._thread = threading.Thread(target=self._run, name="stub-telegram", daemon=True)
        self._thread.start()
        if not self._started.wait(timeout=10):
            raise RuntimeError("stub Telegram server did not start")
        return self

    def stop(self):
        if self._loop is None:
            return
        future = asyncio.run_coroutine_threadsafe(self._shutdown(), self._loop)
        future.result(timeout=10)
        self._loop.call_soon_threadsafe(self._loop.stop)
        self._thread.join(timeout=10)

    def _run(self):
        self._loop = asyncio.new_event_loop()
        asyncio.set_event_loop(self._loop)
        self._loop.run_until_complete(self._startup())
        self._started.set()
        self._loop.run_forever()
        self._loop.close()

    async def _startup(self):
        self._updates_event = asyncio.Event()
        app = web.Application()
        app.router.add_route("*", "/bot{token}/{method}", self._handle_method)
        app.router.add_get("/file/bot{token}/{path:.*}", self._handle_file)
        self._runner = web.AppRunner(app)
        await self._runner.setup()
        site = web.TCPSite(self._runner, "127.0.0.1", 0)
        await site.start()
        port = site._server.sockets[0].getsockname()[1]
        self.base_url = f"http://127.0.0.1:{port}"

    async def _shutdown(self):
        if self._runner is not None:
            await self._runner.cleanup()

    # --- test-facing API ---

    def push_update(self, update: dict) -> int:
        """Queue an update (without update_id) and return the assigned id."""
        with self._lock:
            update_id = next(self._update_ids)
            self._updates.append({"update_id": update_id, **update})
            self._last_pushed_id = update_id
        if self._loop is not None:
            self._loop.call_soon_threadsafe(self._updates_event.set)
        return update_id

    def next_user_message_id(self) -> int:
        return next(self._user_message_ids)

    def next_callback_id(self) -> str:
        return str(next(self._callback_ids))

    def wait_idle(self, quiet: float = 0.3, timeout: float = 10.0):
        """Block until every pushed update was delivered to the bot and it then made no
        API call (other than getUpdates) for `quiet` seconds."""
        deadline = time.monotonic() + timeout
        while True:
            with self._lock:
                delivered = self._last_delivered_id >= self._last_pushed_id
                last = max(
                    [call.timestamp for call in self.calls if call.method != "getUpdates"] + [self._last_delivery_time]
                )
            now = time.monotonic()
            if delivered and now - last >= quiet:
                return
            if now > deadline:
                raise TimeoutError(f"bot did not go idle within {timeout}s (all delivered: {delivered})")
            time.sleep(0.02)

    def pending_update_count(self) -> int:
        with self._lock:
            return len(self._updates)

    def fail_next(self, method: str, status: int = 500, description: str = "Internal Server Error", times: int = 1):
        with self._lock:
            self._faults[method] = _Fault(status, description, times)

    def add_file(self, file_id: str, content: bytes):
        self.files[file_id] = content

    def calls_to(self, method: str) -> list[ApiCall]:
        with self._lock:
            return [call for call in self.calls if call.method == method]

    def sent_calls(self) -> list[ApiCall]:
        """Calls that change what users see (everything except polling and bot setup)."""
        ignored = {"getUpdates", "getMe", "deleteWebhook", "setMyCommands", "getFile"}
        with self._lock:
            return [call for call in self.calls if call.method not in ignored]

    def wait_for(self, predicate, timeout: float = 5.0) -> list[ApiCall]:
        """Block until predicate(calls) is truthy; return the calls snapshot."""
        deadline = time.monotonic() + timeout
        with self._calls_changed:
            while not predicate(self.calls):
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    methods = [call.method for call in self.calls]
                    raise TimeoutError(f"condition not met within {timeout}s; calls so far: {methods}")
                self._calls_changed.wait(remaining)
            return list(self.calls)

    def wait_for_method(self, method: str, count: int = 1, timeout: float = 5.0) -> list[ApiCall]:
        self.wait_for(lambda calls: sum(call.method == method for call in calls) >= count, timeout)
        return self.calls_to(method)

    # --- HTTP handlers ---

    async def _read_params(self, request: web.Request) -> dict:
        params = dict(request.query)
        if request.method == "POST" and request.can_read_body:
            if request.content_type == "application/json":
                params.update(await request.json())
            else:
                form = await request.post()
                for key, value in form.items():
                    params[key] = value.file.read() if isinstance(value, web.FileField) else value
        return {key: _decode_param(value) for key, value in params.items()}

    async def _handle_method(self, request: web.Request) -> web.Response:
        if request.match_info["token"] != TOKEN:
            return self._error(401, "Unauthorized")
        method = request.match_info["method"]
        params = await self._read_params(request)

        call = ApiCall(method, params)
        with self._calls_changed:
            fault = self._faults.get(method)
            if fault is not None:
                fault.remaining -= 1
                if fault.remaining <= 0:
                    del self._faults[method]

        if fault is not None:
            response = self._error(fault.status, fault.description)
        elif method == "getUpdates":
            updates = await self._get_updates(params)
            if updates:
                with self._lock:
                    self._last_delivered_id = max(self._last_delivered_id, updates[-1]["update_id"])
                    self._last_delivery_time = time.monotonic()
            response = self._ok(updates)
        else:
            response = self._dispatch(method, params, call)

        with self._calls_changed:
            self.calls.append(call)
            self._calls_changed.notify_all()
        return response

    def _dispatch(self, method: str, params: dict, call: ApiCall) -> web.Response:
        if method == "getMe":
            return self._ok(self._bot_full_info())
        if method == "deleteWebhook":
            if str(params.get("drop_pending_updates", "")).lower() == "true":
                with self._lock:
                    self._updates.clear()
                    # Dropped updates count as handled for wait_idle().
                    self._last_delivered_id = self._last_pushed_id
            return self._ok(True)
        if method == "getFile":
            file_id = params.get("file_id", "")
            if file_id not in self.files:
                return self._error(400, "Bad Request: invalid file_id")
            return self._ok({"file_id": file_id, "file_unique_id": file_id, "file_path": f"files/{file_id}"})
        if method == "getChat":
            chat_id = int(params.get("chat_id", 0))
            return self._ok({"id": chat_id, "type": "group" if chat_id < 0 else "private", "title": f"chat {chat_id}"})
        if method in TRUE_METHODS:
            return self._ok(True)
        if method.startswith(("send", "edit")):
            call.result = self._message_result(params)
            return self._ok(call.result)
        return self._error(404, f"Not Found: method {method} is not stubbed")

    async def _handle_file(self, request: web.Request) -> web.Response:
        file_id = request.match_info["path"].removeprefix("files/")
        if file_id not in self.files:
            return web.Response(status=404)
        return web.Response(body=self.files[file_id])

    def _drop_disallowed(self):
        """Like Telegram, never deliver update types outside allowed_updates (empty: all). Needs the lock."""
        if not self._allowed_updates:
            return
        kept = [update for update in self._updates if any(kind in update for kind in self._allowed_updates)]
        if len(kept) != len(self._updates):
            self._last_delivered_id = max(self._last_delivered_id, self._updates[-1]["update_id"])
            self._updates = kept

    async def _get_updates(self, params: dict) -> list[dict]:
        if params.get("allowed_updates") is not None:
            # Bot API semantics: the setting persists until another list is given.
            self._allowed_updates = params["allowed_updates"]
        offset = int(params.get("offset", 0) or 0)
        limit = int(params.get("limit", 100) or 100)
        timeout = min(float(params.get("timeout", 0) or 0), self.long_poll_cap)

        if offset < 0:
            # Bot API semantics: return the last |offset| updates and forget every earlier one.
            # The returned updates are not confirmed (pyTelegramBotAPI skip_pending relies on this).
            with self._lock:
                forgotten = self._updates[:offset]
                if forgotten:
                    self._last_delivered_id = max(self._last_delivered_id, forgotten[-1]["update_id"])
                self._updates = self._updates[offset:]
                return list(self._updates)

        with self._lock:
            # Requesting an offset confirms every earlier update.
            self._updates = [update for update in self._updates if update["update_id"] >= offset]
            self._drop_disallowed()
            if self._updates:
                return self._updates[:limit]
            self._updates_event.clear()

        if timeout > 0:
            try:
                await asyncio.wait_for(self._updates_event.wait(), timeout)
            except TimeoutError:
                return []
        with self._lock:
            self._drop_disallowed()
            return self._updates[:limit]

    # --- response builders ---

    @staticmethod
    def _bot_user() -> dict:
        return {"id": BOT_ID, "is_bot": True, "first_name": "Stub", "username": BOT_USERNAME}

    @classmethod
    def _bot_full_info(cls) -> dict:
        """getMe result. Newer clients (aiogram) require the bot capability flags."""
        flags = (
            "can_join_groups",
            "can_read_all_group_messages",
            "supports_guest_queries",
            "supports_inline_queries",
            "needs_inline_query_location",
            "can_connect_to_business",
            "has_main_web_app",
            "has_topics_enabled",
            "allows_users_to_create_topics",
            "has_topic_sidebar",
            "can_manage_bots",
            "supports_join_request_queries",
        )
        return {**cls._bot_user(), **dict.fromkeys(flags, False), "can_join_groups": True}

    def _message_result(self, params: dict) -> dict:
        chat_id = params.get("chat_id", 0)
        message_id = params.get("message_id") or next(self._message_ids)
        result = {
            "message_id": int(message_id),
            "date": int(time.time()),
            "chat": {"id": int(chat_id), "type": "private" if int(chat_id) > 0 else "group"},
            "from": self._bot_user(),
        }
        for key in ("text", "caption", "reply_markup"):
            if key in params:
                result[key] = params[key]
        return result

    @staticmethod
    def _ok(result) -> web.Response:
        return web.json_response({"ok": True, "result": result})

    @staticmethod
    def _error(status: int, description: str) -> web.Response:
        return web.json_response({"ok": False, "error_code": status, "description": description}, status=status)
