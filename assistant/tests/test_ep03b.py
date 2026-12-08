"""Assignment for episode 3b: a conversation outlives the bot, then stays usable, then can be erased.

Run from the assistant folder:   uv run pytest tests/test_ep03b.py

No Telegram token and no API key are needed: `fake_telegram.py` stands in for Telegram's servers and a
stand-in model replaces Gemini. Each test gets its own database file in a temporary folder.

The first ten tests pass as soon as you have the code from the video, and so do two in part 2 that keep
a solution from deleting too much. The other five fail until you change bot.py.
"""

import asyncio
import sqlite3
from contextlib import closing
from itertools import count
from pathlib import Path

import pytest
from fake_deps import make_deps
from fake_telegram import OWNER, STRANGER, FakeTelegram
from pydantic_ai.conversation import Conversation
from pydantic_ai.conversation_store import ConversationConflict
from pydantic_ai.messages import ModelMessage, ModelResponse, ModelResponsePart, ToolCallPart, UserPromptPart
from pydantic_ai.models.function import AgentInfo, FunctionModel

import bot

ids = count(1)
CHAT = f'telegram:{OWNER}'


def final(text: str) -> list[ModelResponsePart]:
    return [ToolCallPart('final', {'kind': 'chat', 'text': text}, tool_call_id=f'call_{next(ids)}')]


def calendar_call() -> list[ModelResponsePart]:
    return [ToolCallPart('list_events', {'start': '2026-12-08', 'end': '2026-12-08'}, tool_call_id=f'call_{next(ids)}')]


class Script:
    """A stand-in model that answers each request with the next step; the last step repeats.
    A part named 'final' becomes a call of the output tool, which ends the run. It keeps every request."""

    def __init__(self, *steps: list[ModelResponsePart] | Exception) -> None:
        self.steps = list(steps)
        self.requests: list[list[ModelMessage]] = []

    def __call__(self, messages: list[ModelMessage], info: AgentInfo) -> ModelResponse:
        self.requests.append(list(messages))
        step = self.steps[min(len(self.requests), len(self.steps)) - 1]
        if isinstance(step, Exception):
            raise step
        output = info.output_tools[0].name
        parts = [
            ToolCallPart(output, p.args, tool_call_id=p.tool_call_id) if isinstance(p, ToolCallPart) and p.tool_name == 'final' else p
            for p in step
        ]
        return ModelResponse(parts=parts)

    def prompts(self, request: int) -> list[str]:
        """Every message from a person that the model was sent in one request, oldest first."""
        return [str(p.content) for m in self.requests[request] for p in m.parts if isinstance(p, UserPromptPart)]


def poll(telegram: FakeTelegram, script: Script, store: bot.SqliteConversationStore) -> None:
    """Run bot.poll_once once against the stand-ins: it answers every message waiting in the queue, in order."""

    async def go() -> None:
        async with telegram.client() as client:
            with bot.agent.override(model=FunctionModel(script)):
                await bot.poll_once(client, 0, make_deps(), store)

    asyncio.run(go())


def says(telegram: FakeTelegram, *texts: str, chat_id: int = OWNER) -> FakeTelegram:
    for text in texts:
        telegram.user_sends(text, chat_id=chat_id)
    return telegram


def rows(path: Path, query: str) -> list[tuple]:
    """Read the database file as anyone could, with a connection of our own."""
    with closing(sqlite3.connect(path)) as db:  # `with sqlite3.connect()` alone commits but never closes
        return db.execute(query).fetchall()


@pytest.fixture
def path(tmp_path: Path) -> Path:
    return tmp_path / 'assistant.db'


@pytest.fixture(autouse=True)
def no_owner(monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setattr(bot, 'OWNER_ID', None, raising=False)


# ---------- already true after the video ----------


def test_a_restart_remembers_the_conversation(path: Path):
    poll(says(FakeTelegram(), 'Remind me to call the dentist tomorrow at 3pm.'), Script(final('I will remind you at 3pm.')), bot.SqliteConversationStore(str(path)))

    script = Script(final('Moved to 4pm.'))  # a new store on the same file: the bot after a restart
    poll(says(FakeTelegram(), 'Make it 4pm instead.'), script, bot.SqliteConversationStore(str(path)))

    assert len(script.prompts(0)) == 2, 'the request after the restart holds both of your messages'
    assert script.prompts(0)[0].endswith('Remind me to call the dentist tomorrow at 3pm.')


def test_each_message_is_stored_once(path: Path):
    store = bot.SqliteConversationStore(str(path))
    poll(says(FakeTelegram(), 'first'), Script(final('one')), store)
    assert rows(path, 'SELECT count(*) FROM entries') == [(3,)], 'your message, the answer, the closing tool result'

    poll(says(FakeTelegram(), 'second'), Script(final('two')), store)

    assert rows(path, 'SELECT count(*) FROM entries') == [(6,)], 'the second run appended its own three, nothing twice'
    assert len(asyncio.run(store.load(CHAT)).messages) == 6, 'loaded back as stored: the run merges two of them only when it sends them'


def test_the_entries_form_a_chain(path: Path):
    store = bot.SqliteConversationStore(str(path))
    poll(says(FakeTelegram(), 'first', 'second'), Script(final('one'), final('two')), store)

    chain = dict(rows(path, 'SELECT id, parent_id FROM entries'))
    (head,) = rows(path, 'SELECT record FROM records')
    entry, walked = bot.RECORD.validate_json(head[0]).head_id, 0
    while entry is not None:
        entry, walked = chain[entry], walked + 1
    assert walked == len(chain) == 6, 'from the head, each entry leads to the one before, back to the first'


def test_the_file_holds_the_messages_as_json(path: Path):
    poll(says(FakeTelegram(), 'My door code is 4821.'), Script(final('Noted.')), bot.SqliteConversationStore(str(path)))

    stored = [message for (message,) in rows(path, 'SELECT message FROM entries')]
    assert any('4821' in message for message in stored), 'the text is in the file, readable by anyone who can open it'


def test_a_failed_run_saves_nothing(path: Path):
    store = bot.SqliteConversationStore(str(path))
    script = Script(final('one'), RuntimeError('the model provider is not answering'), final('three'))
    poll(says(FakeTelegram(), 'first', 'second, during the outage', 'third'), script, store)

    assert not any('outage' in prompt for prompt in script.prompts(2)), 'the failed run added nothing'
    assert rows(path, 'SELECT count(*) FROM entries') == [(6,)]


def test_each_chat_has_its_own_record(path: Path):
    store = bot.SqliteConversationStore(str(path))
    telegram = says(FakeTelegram(), 'My door code is 4821.')
    says(telegram, 'What did the last person tell you?', chat_id=STRANGER)
    script = Script(final('Noted.'), final('Hello.'))
    poll(telegram, script, store)

    assert sorted(rows(path, 'SELECT conversation_id FROM records')) == [(CHAT,), (f'telegram:{STRANGER}',)]
    assert len(script.prompts(1)) == 1, "another chat's messages were sent along"


def test_the_record_carries_the_usage_of_every_run(path: Path):
    store = bot.SqliteConversationStore(str(path))
    poll(says(FakeTelegram(), 'first', 'second'), Script(calendar_call(), final('one'), final('two')), store)

    assert asyncio.run(store.read_record(CHAT)).usage.requests == 3, 'two requests for the first message, one for the second'


def test_a_stale_save_is_refused(path: Path):
    """Two copies loaded at the same revision: the first save moves it, so the second would drop the first's messages."""
    store = bot.SqliteConversationStore(str(path))
    poll(says(FakeTelegram(), 'first'), Script(final('one')), store)
    one, two = asyncio.run(store.load(CHAT)), asyncio.run(store.load(CHAT))

    async def run_and_save(conversation: Conversation, text: str) -> None:
        with bot.agent.override(model=FunctionModel(Script(final(text)))):
            await store.save(await bot.agent.run(text, deps=make_deps(), conversation=conversation))

    asyncio.run(run_and_save(one, 'saved first'))
    with pytest.raises(ConversationConflict):
        asyncio.run(run_and_save(two, 'saved second'))
    assert rows(path, 'SELECT count(*) FROM entries') == [(6,)], 'the refused save left none of its entries behind'


def test_a_new_conversation_is_not_saved_over_a_stored_one(path: Path):
    store = bot.SqliteConversationStore(str(path))
    poll(says(FakeTelegram(), 'first'), Script(final('one')), store)

    with pytest.raises(ConversationConflict):
        asyncio.run(store.save(Conversation(conversation_id=CHAT)))  # not loaded, so it expects no record


class Stop(Exception):
    pass


def test_main_opens_the_file_named_by_assistant_db(monkeypatch: pytest.MonkeyPatch, path: Path):
    for name in ('TELEGRAM_BOT_TOKEN', 'CALENDAR_ICS_URL', 'IMAP_HOST', 'IMAP_USER', 'IMAP_PASSWORD', 'IMAP_FOLDER'):
        monkeypatch.setenv(name, 'set-for-this-test')
    monkeypatch.setenv('TIME_ZONE', 'UTC')
    monkeypatch.setenv('ASSISTANT_DB', str(path))

    async def first_poll(telegram, offset, deps, store):
        raise Stop

    monkeypatch.setattr(bot, 'poll_once', first_poll)
    with pytest.raises(Stop):
        asyncio.run(bot.main())
    assert path.exists() and rows(path, 'SELECT count(*) FROM records') == [(0,)]


# ---------- part 1: the 51st request ----------


def test_the_conversation_still_answers_after_fifty_requests(path: Path):
    """Fifty-one short messages, one model request each, in one conversation."""
    telegram, script = FakeTelegram(), Script(final('ok'))
    says(telegram, *(f'message {n}' for n in range(1, 52)))

    poll(telegram, script, bot.SqliteConversationStore(str(path)))

    assert len(script.requests) == 51, 'the 51st message never reached the model'
    assert telegram.sent[-1]['text'] == 'ok'


def test_one_message_still_gets_at_most_fifty_requests(path: Path):
    """A model that calls a tool forever must still be stopped, after the same 50 requests as before 3b."""
    store = bot.SqliteConversationStore(str(path))
    poll(says(FakeTelegram(), 'hello'), Script(final('hi')), store)

    telegram, script = says(FakeTelegram(), 'What is on tomorrow?'), Script(calendar_call())
    poll(telegram, script, store)

    assert len(script.requests) == 50, 'the second message was cut off at a different count'
    assert telegram.sent[-1]['text'].startswith('Sorry'), 'and the run that never ended failed'


# ---------- part 2: /new erases ----------


def test_new_erases_the_messages_from_the_file(path: Path):
    telegram = says(FakeTelegram(), 'My door code is 4821.', '/new')
    poll(telegram, Script(final('Noted.')), bot.SqliteConversationStore(str(path)))

    stored = [message for (message,) in rows(path, 'SELECT message FROM entries')]
    assert not any('4821' in message for message in stored), 'after /new the door code is still in the file'
    assert rows(path, 'SELECT count(*) FROM records') == [(0,)]


def test_new_leaves_no_entry_behind(path: Path):
    telegram = says(FakeTelegram(), 'first', 'second', '/new')
    poll(telegram, Script(final('one'), final('two')), bot.SqliteConversationStore(str(path)))

    assert rows(path, 'SELECT count(*) FROM entries') == [(0,)]


def test_new_keeps_the_other_chats_messages(path: Path):
    store = bot.SqliteConversationStore(str(path))
    telegram = says(FakeTelegram(), 'My door code is 4821.')
    says(telegram, 'hello', '/new', chat_id=STRANGER)
    poll(telegram, Script(final('Noted.'), final('Hi.')), store)

    assert len(asyncio.run(store.load(CHAT)).messages) == 3, "/new in one chat erased another chat's messages"


def test_a_fork_keeps_the_history_it_shares(path: Path):
    """A fork points into the entries of the conversation it was made from: deleting that one must leave them."""
    store = bot.SqliteConversationStore(str(path))
    poll(says(FakeTelegram(), 'My door code is 4821.'), Script(final('Noted.')), store)
    asyncio.run(store.fork(CHAT, new_conversation_id='kept'))

    poll(says(FakeTelegram(), '/new'), Script(final('never used')), store)

    kept = asyncio.run(store.load('kept'))
    assert kept is not None and len(kept.messages) == 3, "the fork's messages were deleted with the conversation it came from"


def test_delete_erases_a_branch_it_left(path: Path):
    """A branch the conversation left is still part of it: deleting the conversation deletes it too."""
    store = bot.SqliteConversationStore(str(path))
    poll(says(FakeTelegram(), 'first', 'My door code is 4821.'), Script(final('one'), final('Noted.')), store)
    record = asyncio.run(store.read_record(CHAT))
    asyncio.run(store.save(asyncio.run(store.branch(CHAT, at=3, expected_revision=record.revision))))
    assert asyncio.run(store.read_record(CHAT)).branches, 'the branch was not recorded'

    poll(says(FakeTelegram(), '/new'), Script(final('never used')), store)

    assert rows(path, 'SELECT count(*) FROM entries') == [(0,)], 'the branch it left is still in the file'
