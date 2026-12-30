"""Unit tests for Matrix mention detection, stripping, and group context formatting."""

from __future__ import annotations

import asyncio
import tempfile
import types
import unittest

from tests._stubs import ensure_httpx_stub, ensure_markdown_stub, ensure_nio_stub

ensure_httpx_stub()
ensure_markdown_stub()
ensure_nio_stub()

from app.config import Settings
from app.database import Database, RoomMessageRecord
from app.dify_client import DifyChatResult
from app.i18n import set_language
from app.matrix_bot import (
    LoginResponse,
    MatrixBot,
    build_matrix_message_content,
    format_room_history,
    is_bot_mentioned,
    match_wake_word,
    strip_bot_mention,
    strip_leading_wake_word,
)


class TestMatrixBotHelpers(unittest.TestCase):
    def test_mention_detection_variants(self) -> None:
        bot_id = "@difybot:example.org"

        # 1. Standard MSC3952 m.mentions
        self.assertTrue(
            is_bot_mentioned(
                body="hello",
                formatted_body=None,
                source={"content": {"m.mentions": {"user_ids": [bot_id]}}},
                bot_user_id=bot_id,
            )
        )
        # 2. matrix.to link in formatted_body
        self.assertTrue(
            is_bot_mentioned(
                body="DifyBot: summary please",
                formatted_body=f'<a href="https://matrix.to/#/{bot_id}">DifyBot</a>: summary please',
                source={},
                bot_user_id=bot_id,
                bot_display_name="DifyBot",
            )
        )
        # 3. Plain @localpart
        self.assertTrue(
            is_bot_mentioned(
                body="@difybot 帮我查一下",
                formatted_body=None,
                source={},
                bot_user_id=bot_id,
            )
        )
        # 4. Command prefix
        self.assertTrue(
            is_bot_mentioned(
                body="!ai 总结一下",
                formatted_body=None,
                source={},
                bot_user_id=bot_id,
                command_prefix="!ai",
            )
        )
        # 5. Unrelated message
        self.assertFalse(
            is_bot_mentioned(
                body="大家下午好",
                formatted_body=None,
                source={},
                bot_user_id=bot_id,
                bot_display_name="DifyBot",
                command_prefix="!ai",
            )
        )

    def test_strip_bot_mention(self) -> None:
        self.assertEqual(
            strip_bot_mention(
                body="@difybot: 总结群聊",
                bot_user_id="@difybot:example.org",
                bot_display_name="DifyBot",
            ),
            "总结群聊",
        )
        self.assertEqual(
            strip_bot_mention(
                body="!ai 明天天气如何",
                bot_user_id="@difybot:example.org",
                command_prefix="!ai",
            ),
            "明天天气如何",
        )

    def test_format_room_history(self) -> None:
        self.assertEqual(format_room_history([]), "")
        history = [
            RoomMessageRecord(
                room_id="!r:org",
                event_id="$1",
                sender_id="@alice:org",
                sender_name="Alice",
                body="下午三点开会",
                timestamp_ms=100,
            ),
            RoomMessageRecord(
                room_id="!r:org",
                event_id="$2",
                sender_id="@bob:org",
                sender_name="Bob",
                body="收到",
                timestamp_ms=200,
            ),
        ]
        formatted = format_room_history(history)
        self.assertEqual(
            formatted,
            "Alice (@alice:org): 下午三点开会\nBob (@bob:org): 收到",
        )

    def test_build_matrix_message_content_with_mention(self) -> None:
        payload = build_matrix_message_content(
            text="Task done",
            mention_user_id="@alice:example.org",
            mention_label="Alice",
        )
        self.assertEqual(payload["m.mentions"], {"user_ids": ["@alice:example.org"]})
        self.assertIn("https://matrix.to/#/@alice:example.org", payload["formatted_body"])
        self.assertTrue(payload["body"].startswith("@Alice"))

    def test_deliver_task_result_routing(self) -> None:
        db = Database(":memory:")
        with tempfile.TemporaryDirectory() as tmpdir:
            settings = Settings(
                matrix_homeserver="https://matrix.example.org",
                matrix_user_id="@bot:example.org",
                matrix_access_token="tok",
                matrix_password="",
                matrix_device_id="DEV",
                matrix_auto_join=True,
                matrix_group_context_limit=10,
                matrix_command_prefix="",
                matrix_typing_interval_seconds=15,
                matrix_typing_timeout_ms=30000,
                dify_base_url="https://api.dify.ai/v1",
                dify_api_key="key",
                dify_timeout_seconds=60.0,
                dify_scheduled_user="scheduler",
                timezone="Asia/Shanghai",
                database_path=":memory:",
                host="0.0.0.0",
                port=8000,
                log_level="INFO",
                mcp_auth_token="",
                matrix_e2ee_enabled=True,
                matrix_store_path=tmpdir,
                matrix_trust_all_devices=True,
            )
            bot = MatrixBot(settings=settings, db=db, dify_client=object())  # type: ignore[arg-type]

            sent_calls: list[dict] = []
            created_dms: list[dict] = []

            async def _fake_send_markdown(
                room_id: str,
                text: str,
                mention_user_id: str | None = None,
                mention_label: str | None = None,
                mention_fallback_name: str | None = None,
            ):
                sent_calls.append(
                    {
                        "room_id": room_id,
                        "text": text,
                        "mention_user_id": mention_user_id,
                        "mention_label": mention_label,
                        "mention_fallback_name": mention_fallback_name,
                    }
                )
                return "$evt"

            async def _fake_room_create(**kwargs):
                created_dms.append(kwargs)
                return types.SimpleNamespace(room_id="!dm_new:example.org")

            bot.send_markdown = _fake_send_markdown  # type: ignore[method-assign]
            bot._client.room_create = _fake_room_create  # type: ignore[attr-defined]

            # Setup a known group room with Alice
            fake_group = types.SimpleNamespace(
                room_id="!group:example.org",
                member_count=5,
                users={"@alice:example.org": types.SimpleNamespace(display_name="Alice")},
                user_name=lambda uid: "Alice" if uid == "@alice:example.org" else uid,
            )
            bot._client.rooms = {"!group:example.org": fake_group}

            # 1. Both empty -> silent (no message sent)
            asyncio.run(bot.deliver_task_result("", "", "hello"))
            self.assertEqual(len(sent_calls), 0)

            # 2. Group room + empty user_id -> send to group without mention
            asyncio.run(bot.deliver_task_result("!group:example.org", "", "group notice"))
            self.assertEqual(sent_calls[-1]["room_id"], "!group:example.org")
            self.assertIsNone(sent_calls[-1]["mention_user_id"])
            self.assertIsNone(sent_calls[-1]["mention_fallback_name"])

            # 3. Group room + user_id (or display name resolved to MXID) -> send to group and @mention user
            asyncio.run(bot.deliver_task_result("!group:example.org", "Alice", "hi alice"))
            self.assertEqual(sent_calls[-1]["room_id"], "!group:example.org")
            self.assertEqual(sent_calls[-1]["mention_user_id"], "@alice:example.org")
            self.assertEqual(sent_calls[-1]["mention_label"], "Alice")

            # 4. Empty room_id + user_id -> create/find encrypted DM and send directly
            asyncio.run(bot.deliver_task_result("", "@bob:example.org", "dm bob"))
            self.assertEqual(len(created_dms), 1)
            self.assertEqual(created_dms[0]["invite"], ["@bob:example.org"])
            self.assertEqual(
                created_dms[0]["initial_state"][0]["type"], "m.room.encryption"
            )
            self.assertEqual(sent_calls[-1]["room_id"], "!dm_new:example.org")
            self.assertIsNone(sent_calls[-1]["mention_user_id"])

            # 5. Live validation against connected bot state catches hallucinations
            bot._connected = True
            self.assertEqual(
                bot.validate_task_target("!group:example.org", "Alice"),
                ("!group:example.org", "@alice:example.org"),
            )
            self.assertEqual(
                bot.validate_task_target("null", "$user_id"),
                ("", ""),
            )
            with self.assertRaises(ValueError):
                bot.validate_task_target("!not_joined:example.org", "")
            with self.assertRaises(ValueError):
                bot.validate_task_target("!group:example.org", "ghost_user")
            with self.assertRaises(ValueError):
                bot.validate_task_target("", "@ghost:example.org")

            # 6. Stale or invalid delivery targets do not raise at runtime
            before_count = len(sent_calls)
            asyncio.run(bot.deliver_task_result("not_a_room", "", "should skip"))
            asyncio.run(bot.deliver_task_result("!not_joined:example.org", "", "should skip"))
            self.assertEqual(len(sent_calls), before_count)

            # 7. Auto-trust devices verifies unverified devices in device_store
            fake_device = types.SimpleNamespace(verified=False)
            verified_calls: list[object] = []
            bot._client.device_store = types.SimpleNamespace(
                users=["@alice:example.org"],
                active_user_devices=lambda uid: [fake_device] if uid == "@alice:example.org" else [],
            )
            bot._client.verify_device = lambda dev: verified_calls.append(dev)
            bot._trust_devices(["@alice:example.org"])
            self.assertEqual(verified_calls, [fake_device])
        db.close()

    def test_authenticate_access_token_and_session_restore(self) -> None:
        class _DummyLoginResp(LoginResponse):
            def __init__(self, user_id: str, device_id: str, access_token: str) -> None:
                self.user_id = user_id
                self.device_id = device_id
                self.access_token = access_token

        db = Database(":memory:")
        with tempfile.TemporaryDirectory() as tmpdir:
            # 1. Access token authentication (must not assign read-only AsyncClient.logged_in)
            token_settings = Settings(
                matrix_homeserver="https://matrix.example.org",
                matrix_user_id="@bot:example.org",
                matrix_access_token="tok_env",
                matrix_password="",
                matrix_device_id="DIFY_MATRIX_BOT",
                matrix_auto_join=True,
                matrix_group_context_limit=10,
                matrix_command_prefix="",
                matrix_typing_interval_seconds=15,
                matrix_typing_timeout_ms=30000,
                dify_base_url="https://api.dify.ai/v1",
                dify_api_key="key",
                dify_timeout_seconds=60.0,
                dify_scheduled_user="scheduler",
                timezone="Asia/Shanghai",
                database_path=":memory:",
                host="0.0.0.0",
                port=8000,
                log_level="INFO",
                mcp_auth_token="",
                matrix_e2ee_enabled=True,
                matrix_store_path=tmpdir,
                matrix_trust_all_devices=True,
            )
            bot = MatrixBot(settings=token_settings, db=db, dify_client=object())  # type: ignore[arg-type]
            load_calls: list[str] = []

            async def _fake_whoami():
                return types.SimpleNamespace(
                    user_id="@bot:example.org",
                    device_id="REAL_DEV_1",
                )

            bot._client.whoami = _fake_whoami  # type: ignore[attr-defined]
            bot._client.load_store = lambda: load_calls.append("loaded")  # type: ignore[attr-defined]

            asyncio.run(bot._authenticate())
            self.assertTrue(bot._client.logged_in)
            self.assertEqual(bot._client.device_id, "REAL_DEV_1")
            self.assertEqual(load_calls, ["loaded"])

            # 2. Expired saved session falls back to password login and saves new session
            db.save_bot_session(
                homeserver="https://matrix.example.org",
                user_id="@bot:example.org",
                device_id="OLD_DEV",
                access_token="expired_tok",
            )
            pw_settings = Settings(
                matrix_homeserver="https://matrix.example.org",
                matrix_user_id="@bot:example.org",
                matrix_access_token="",
                matrix_password="secret",
                matrix_device_id="DIFY_MATRIX_BOT",
                matrix_auto_join=True,
                matrix_group_context_limit=10,
                matrix_command_prefix="",
                matrix_typing_interval_seconds=15,
                matrix_typing_timeout_ms=30000,
                dify_base_url="https://api.dify.ai/v1",
                dify_api_key="key",
                dify_timeout_seconds=60.0,
                dify_scheduled_user="scheduler",
                timezone="Asia/Shanghai",
                database_path=":memory:",
                host="0.0.0.0",
                port=8000,
                log_level="INFO",
                mcp_auth_token="",
                matrix_e2ee_enabled=True,
                matrix_store_path=tmpdir,
                matrix_trust_all_devices=True,
            )
            bot2 = MatrixBot(settings=pw_settings, db=db, dify_client=object())  # type: ignore[arg-type]

            async def _expired_whoami():
                return types.SimpleNamespace(message="Unknown token")

            async def _fake_login(password: str, device_name: str):
                bot2._client.access_token = "fresh_tok"
                bot2._client.user_id = "@bot:example.org"
                bot2._client.device_id = "NEW_DEV"
                return _DummyLoginResp("@bot:example.org", "NEW_DEV", "fresh_tok")

            bot2._client.whoami = _expired_whoami  # type: ignore[attr-defined]
            bot2._client.login = _fake_login  # type: ignore[attr-defined]

            asyncio.run(bot2._authenticate())
            self.assertTrue(bot2._client.logged_in)
            saved = db.get_bot_session("https://matrix.example.org", "@bot:example.org")
            self.assertIsNotNone(saved)
            self.assertEqual(saved.access_token, "fresh_tok")
            self.assertEqual(saved.device_id, "NEW_DEV")
        db.close()

    def test_wake_words_detection_and_stripping(self) -> None:
        wake_words = ("小助手", "hey bot")
        self.assertEqual(match_wake_word("小助手，今天天气怎么样", wake_words), "小助手")
        self.assertEqual(match_wake_word("Hey Bot, summarize this", wake_words), "hey bot")
        # Latin whole-word boundary prevents accidental substring matches
        self.assertIsNone(match_wake_word("they bother me", wake_words))

        self.assertTrue(
            is_bot_mentioned(
                body="小助手，帮我定个闹钟",
                formatted_body=None,
                source={},
                bot_user_id="@difybot:example.org",
                wake_words=wake_words,
            )
        )
        self.assertEqual(
            strip_leading_wake_word("小助手：查一下日程", wake_words),
            "查一下日程",
        )
        self.assertEqual(
            strip_bot_mention(
                body="Hey Bot: what is new?",
                bot_user_id="@difybot:example.org",
                wake_words=wake_words,
            ),
            "what is new?",
        )

    def test_voice_message_stt_history_and_wake_word_activation(self) -> None:
        set_language("zh")
        self.addCleanup(lambda: set_language("en"))

        db = Database(":memory:")
        with tempfile.TemporaryDirectory() as tmpdir:
            settings = Settings(
                matrix_homeserver="https://matrix.example.org",
                matrix_user_id="@bot:example.org",
                matrix_access_token="tok",
                matrix_password="",
                matrix_device_id="DEV",
                matrix_auto_join=True,
                matrix_group_context_limit=10,
                matrix_command_prefix="",
                matrix_typing_interval_seconds=15,
                matrix_typing_timeout_ms=30000,
                dify_base_url="https://api.dify.ai/v1",
                dify_api_key="key",
                dify_timeout_seconds=60.0,
                dify_scheduled_user="scheduler",
                timezone="Asia/Shanghai",
                database_path=":memory:",
                host="0.0.0.0",
                port=8000,
                log_level="INFO",
                mcp_auth_token="",
                matrix_e2ee_enabled=False,
                matrix_store_path=tmpdir,
                matrix_trust_all_devices=True,
                matrix_wake_words=("小助手",),
                stt_enabled=True,
                stt_voice_only=True,
            )

            dify_calls: list[dict] = []

            class _FakeDify:
                async def chat(self, query: str, user: str, conversation_id=None, inputs=None):
                    dify_calls.append({"query": query, "user": user, "inputs": inputs})
                    return DifyChatResult(answer="今天晴天", conversation_id="c1", message_id="m1")

            class _FakeStt:
                def __init__(self) -> None:
                    self.next_text = ""

                async def transcribe(self, audio: bytes, filename: str, mimetype: str = "") -> str:
                    return self.next_text

            stt = _FakeStt()
            bot = MatrixBot(settings=settings, db=db, dify_client=_FakeDify(), stt_client=stt)  # type: ignore[arg-type]
            bot._start_ts_ms = 100

            sent_messages: list[dict] = []

            async def _fake_send_markdown(
                room_id: str,
                text: str,
                mention_user_id: str | None = None,
                mention_label: str | None = None,
                mention_fallback_name: str | None = None,
                reply_to_event_id: str | None = None,
            ):
                sent_messages.append({"room_id": room_id, "text": text, "reply_to": reply_to_event_id})
                return f"$bot_{len(sent_messages)}"

            async def _fake_download(mxc_url: str) -> bytes:
                return b"ogg-bytes"

            async def _fake_typing(room_id: str, typing_state: bool = True, timeout: int = 0):
                return None

            bot.send_markdown = _fake_send_markdown  # type: ignore[method-assign]
            bot._download_media = _fake_download  # type: ignore[method-assign]
            bot._client.room_typing = _fake_typing  # type: ignore[attr-defined]

            fake_group = types.SimpleNamespace(
                room_id="!group:example.org",
                display_name="Team",
                member_count=4,
                users={
                    "@alice:example.org": types.SimpleNamespace(display_name="Alice"),
                    "@bot:example.org": types.SimpleNamespace(display_name="Bot"),
                },
                user_name=lambda uid: "Alice" if uid == "@alice:example.org" else "Bot",
            )

            async def _run() -> None:
                # 1. Plain voice message without wake word: transcribes + stores in history, does NOT call Dify
                stt.next_text = "大家下午三点开会"
                ev1 = types.SimpleNamespace(
                    event_id="$v1",
                    sender="@alice:example.org",
                    server_timestamp=200,
                    url="mxc://example.org/v1",
                    body="voice.ogg",
                    mimetype="audio/ogg",
                    source={"content": {"org.matrix.msc3245.voice": {}, "info": {"mimetype": "audio/ogg", "size": 100}}},
                )
                await bot._handle_voice_message(fake_group, ev1)  # type: ignore[arg-type]
                self.assertEqual(len(dify_calls), 0)
                self.assertIn("语音转文字（来自 Alice）", sent_messages[-1]["text"])
                self.assertEqual(sent_messages[-1]["reply_to"], "$v1")

                # 2. Voice message containing wake word: transcribes AND triggers Dify with stripped query
                stt.next_text = "小助手，今天天气怎么样"
                ev2 = types.SimpleNamespace(
                    event_id="$v2",
                    sender="@alice:example.org",
                    server_timestamp=300,
                    url="mxc://example.org/v2",
                    body="voice.ogg",
                    mimetype="audio/ogg",
                    source={"content": {"org.matrix.msc3245.voice": {}, "info": {"mimetype": "audio/ogg", "size": 100}}},
                )
                await bot._handle_voice_message(fake_group, ev2)  # type: ignore[arg-type]
                await asyncio.gather(*list(bot._inflight_tasks))

                self.assertEqual(len(dify_calls), 1)
                self.assertEqual(dify_calls[0]["query"], "今天天气怎么样")
                recent = db.get_recent_room_messages("!group:example.org", limit=10)
                self.assertTrue(any(m.body == "[语音消息转写] 大家下午三点开会" for m in recent))

            asyncio.run(_run())
        db.close()

    def test_on_invite_retries_http_on_bad_json(self) -> None:
        db = Database(":memory:")
        with tempfile.TemporaryDirectory() as tmpdir:
            settings = Settings(
                matrix_homeserver="https://matrix.example.org",
                matrix_user_id="@bot:example.org",
                matrix_access_token="tok",
                matrix_password="",
                matrix_device_id="DEV",
                matrix_auto_join=True,
                matrix_group_context_limit=10,
                matrix_command_prefix="",
                matrix_typing_interval_seconds=15,
                matrix_typing_timeout_ms=30000,
                dify_base_url="https://api.dify.ai/v1",
                dify_api_key="key",
                dify_timeout_seconds=60.0,
                dify_scheduled_user="scheduler",
                timezone="Asia/Shanghai",
                database_path=":memory:",
                host="0.0.0.0",
                port=8000,
                log_level="INFO",
                mcp_auth_token="",
                matrix_e2ee_enabled=False,
                matrix_store_path=tmpdir,
                matrix_trust_all_devices=True,
            )
            bot = MatrixBot(settings=settings, db=db, dify_client=object())  # type: ignore[arg-type]
            bot._client.user_id = "@bot:example.org"
            bot._client.access_token = "tok"

            join_responses = [
                types.SimpleNamespace(status_code="M_BAD_JSON", message="EOF"),
                types.SimpleNamespace(room_id="!ok:example.org"),
            ]

            async def _fake_join(room_id: str):
                return join_responses.pop(0)

            bot._client.join = _fake_join  # type: ignore[method-assign]

            http_posts: list[dict] = []

            class _FakeHttpClient:
                def __init__(self, *args, **kwargs) -> None:
                    pass

                async def __aenter__(self):
                    return self

                async def __aexit__(self, exc_type, exc, tb):
                    return False

                async def post(self, url: str, headers=None, json=None):
                    http_posts.append({"url": url, "headers": headers, "json": json})
                    return types.SimpleNamespace(status_code=200, text='{"room_id":"!r:example.org"}')

            import app.matrix_bot as mb

            orig_async_client = mb.httpx.AsyncClient
            mb.httpx.AsyncClient = _FakeHttpClient  # type: ignore[misc]
            try:
                room = types.SimpleNamespace(room_id="!abc:example.org")
                event = types.SimpleNamespace(
                    state_key="@bot:example.org",
                    membership="invite",
                    sender="@alice:example.org",
                )
                asyncio.run(bot._on_invite(room, event))  # type: ignore[arg-type]
                self.assertEqual(len(http_posts), 1)
                self.assertEqual(
                    http_posts[0]["url"],
                    "https://matrix.example.org/_matrix/client/v3/join/%21abc%3Aexample.org",
                )
                self.assertEqual(http_posts[0]["headers"], {"Authorization": "Bearer tok"})
                self.assertEqual(http_posts[0]["json"], {})

                # Second invite succeeds via nio directly; HTTP fallback must not be called
                room_ok = types.SimpleNamespace(room_id="!ok:example.org")
                asyncio.run(bot._on_invite(room_ok, event))  # type: ignore[arg-type]
                self.assertEqual(len(http_posts), 1)
            finally:
                mb.httpx.AsyncClient = orig_async_client  # type: ignore[misc]
        db.close()


if __name__ == "__main__":
    unittest.main()
