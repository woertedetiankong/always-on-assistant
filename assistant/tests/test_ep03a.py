"""Assignment for episode 3a: `/new` starts a fresh conversation, and every message says when it was sent.

Run from the assistant folder:   uv run pytest tests/test_ep03a.py

No Telegram token and no API key are needed: `fake_telegram.py` stands in for Telegram's servers and a
stand-in model replaces Gemini. The stand-in keeps every request it was sent, so a test can read
what the model would have seen. Nine tests pass as soon as you have the code from the video: the
first seven, and two in part 1 that keep a solution from going too far. The other seven fail until
you change bot.py.
"""

import asyncio
from datetime import datetime
from itertools import count
from zoneinfo import ZoneInfo

import pytest
from fake_deps import fresh_store, make_deps
from fake_telegram import OWNER, STRANGER, FakeTelegram
from pydantic_ai.messages import (
    ModelMessage,
    ModelRequest,
    ModelResponse,
    ModelResponsePart,
    NativeToolCallPart,
    NativeToolReturnPart,
    ToolCallPart,
    ToolReturnPart,
    UserPromptPart,
)
from pydantic_ai.models.function import AgentInfo, FunctionModel

import bot

ids = count(1)
SHANGHAI = ZoneInfo('Asia/Shanghai')
THURSDAY_3PM = int(datetime(2026, 12, 3, 15, 0, tzinfo=ZoneInfo('America/Los_Angeles')).timestamp())
FRIDAY_9AM = int(datetime(2026, 12, 4, 9, 30, tzinfo=ZoneInfo('America/Los_Angeles')).timestamp())


def call(name: str, args: dict) -> list[ModelResponsePart]:
    return [ToolCallPart(name, args, tool_call_id=f'call_{next(ids)}')]


def final(text: str) -> list[ModelResponsePart]:
    return [ToolCallPart('final', {'kind': 'chat', 'text': text}, tool_call_id=f'call_{next(ids)}')]


def search(*queries: str) -> list[ModelResponsePart]:
    """The record of one web search, as Google sends it back inside the model's answer (episode 2c)."""
    call_id = f'search_{next(ids)}'
    return [
        NativeToolCallPart('web_search', {'queries': list(queries)}, tool_call_id=call_id, provider_name='google-gla'),
        NativeToolReturnPart('web_search', {'search_suggestions': '<style>…</style>'}, tool_call_id=call_id, provider_name='google-gla'),
    ]


class Script:
    """A stand-in model that answers each request with the next step: a list of parts, or an error to raise.
    A part named 'final' becomes a call of the output tool, which ends the run. It keeps every request."""

    def __init__(self, *steps: list[ModelResponsePart] | Exception) -> None:
        self.steps = list(steps)
        self.requests: list[list[ModelMessage]] = []
        self.infos: list[AgentInfo] = []

    def __call__(self, messages: list[ModelMessage], info: AgentInfo) -> ModelResponse:
        self.requests.append(list(messages))
        self.infos.append(info)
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

    def replies(self, request: int) -> list[str]:
        """Every earlier Reply of the bot that the model was sent in one request: the text of each output-tool call."""
        output = self.infos[request].output_tools[0].name
        calls = [p for m in self.requests[request] if isinstance(m, ModelResponse) for p in m.parts if isinstance(p, ToolCallPart)]
        return [c.args_as_dict()['text'] for c in calls if c.tool_name == output]

    def tool_results(self, request: int) -> list[str]:
        """The name of every result of one of our own tools that the model was sent in one request."""
        output = self.infos[request].output_tools[0].name
        returns = [p for m in self.requests[request] if isinstance(m, ModelRequest) for p in m.parts if isinstance(p, ToolReturnPart)]
        return [r.tool_name for r in returns if r.tool_name != output]


def poll(telegram: FakeTelegram, script: Script, store=None, deps: bot.Deps | None = None) -> None:
    """Run bot.poll_once once against the stand-ins: it answers every message waiting in the queue, in order.

    Since 3b the conversations live in a store, not a dict: with none given, an empty one."""

    async def go() -> None:
        async with telegram.client() as client:
            with bot.agent.override(model=FunctionModel(script)):
                await bot.poll_once(client, 0, deps or make_deps(), store or fresh_store())

    asyncio.run(go())


@pytest.fixture(autouse=True)
def no_owner(monkeypatch: pytest.MonkeyPatch):
    """Every test starts with no owner set, so the bot answers every chat; one test of part 1 sets one."""
    monkeypatch.setattr(bot, 'OWNER_ID', None, raising=False)


# ---------- already true after the video ----------


def test_the_second_message_carries_the_first_exchange():
    telegram, script = FakeTelegram(), Script(final('I will remind you at 3pm.'), final('Moved to 4pm.'))
    telegram.user_sends('Remind me to call the dentist tomorrow at 3pm.')
    telegram.user_sends('Make it 4pm instead.')

    poll(telegram, script)

    assert len(script.prompts(0)) == 1, 'the first request holds one message from you'
    assert any('dentist' in prompt for prompt in script.prompts(1)), 'the second request holds your first message'
    assert script.prompts(1)[-1].endswith('Make it 4pm instead.'), 'and the new message comes last'
    assert script.replies(1) == ['I will remind you at 3pm.'], "the bot's own first reply is in the second request too"
    assert [m['text'] for m in telegram.sent] == ['I will remind you at 3pm.', 'Moved to 4pm.']


def test_the_history_holds_tool_calls_and_their_results():
    telegram = FakeTelegram()
    script = Script(call('list_events', {'start': '2026-12-05', 'end': '2026-12-05'}), final('Nothing tomorrow.'), final('Still nothing.'))
    telegram.user_sends("What's on my calendar tomorrow?")
    telegram.user_sends('Are you sure?')

    poll(telegram, script)

    assert len(script.requests) == 3, 'two requests for the first message (the tool call, then the reply), one for the second'
    assert script.tool_results(2) == ['list_events'], 'the calendar result is still there, so the model need not ask again'


def test_each_chat_has_its_own_conversation():
    telegram, script = FakeTelegram(), Script(final('Noted.'), final('Hello.'))
    telegram.user_sends('My door code is 4821.', chat_id=OWNER)
    telegram.user_sends('What did the last person tell you?', chat_id=STRANGER)

    poll(telegram, script)

    assert not any('4821' in prompt for prompt in script.prompts(1)), "another chat's messages were sent along"
    assert len(script.prompts(1)) == 1 and script.replies(1) == []


def test_the_conversations_are_kept_in_the_store_handed_in():
    """Since 3b: kept in a store that outlives a restart, where 3a kept a dict that a restart empties."""
    telegram, store = FakeTelegram(), fresh_store()
    telegram.user_sends('first')
    poll(telegram, Script(final('one')), store)

    records = asyncio.run(store.read_records())
    assert [r.conversation_id for r in records] == [f'telegram:{OWNER}'], 'one conversation, under the chat id'
    kinds = [type(message) for message in asyncio.run(store.load(f'telegram:{OWNER}')).messages]
    assert kinds == [ModelRequest, ModelResponse, ModelRequest], 'your message, the answer, and the closing tool result'

    again, script = FakeTelegram(), Script(final('two'))
    again.user_sends('second')
    poll(again, script, fresh_store())  # a new, empty store: a bot that never ran

    assert len(script.prompts(0)) == 1, 'with an empty store the bot remembers nothing'


def test_a_failed_run_leaves_the_conversation_as_it_was():
    telegram = FakeTelegram()
    script = Script(final('one'), RuntimeError('the model provider is not answering'), final('three'))
    telegram.user_sends('first')
    telegram.user_sends('second, during the outage')
    telegram.user_sends('third')

    poll(telegram, script)

    assert len(telegram.sent) == 3 and telegram.sent[2]['text'] == 'three'
    assert any('first' in prompt for prompt in script.prompts(2)), 'the conversation from before the failure is still there'
    assert not any('outage' in prompt for prompt in script.prompts(2)), 'the failed run added nothing to it'


def test_searched_lists_only_what_this_run_searched():
    """The first run's search stays in the history. `new_messages()` keeps it out of the second reply."""
    telegram = FakeTelegram()
    script = Script(search('Lakers game last night') + final('They won.'), final('Luka, with 45.'))
    telegram.user_sends('Did the Lakers win last night?')
    telegram.user_sends('Who was their top scorer?')

    poll(telegram, script)

    assert telegram.sent[0]['text'] == 'They won.\n\nSearched: Lakers game last night'
    assert telegram.sent[1]['text'] == 'Luka, with 45.', 'the second run searched nothing, so it lists nothing'
    kept = [p for m in script.requests[1] if isinstance(m, ModelResponse) for p in m.parts if isinstance(p, NativeToolCallPart)]
    assert len(kept) == 1, 'the record of the first search was sent along with the second message'


class Stop(Exception):
    pass


def test_main_starts_with_no_conversations(monkeypatch: pytest.MonkeyPatch):
    """Run main() with every setting present and stop it at its first poll: no network."""
    for name in ('TELEGRAM_BOT_TOKEN', 'CALENDAR_ICS_URL', 'IMAP_HOST', 'IMAP_USER', 'IMAP_PASSWORD', 'IMAP_FOLDER'):
        monkeypatch.setenv(name, 'set-for-this-test')
    monkeypatch.setenv('TIME_ZONE', 'UTC')
    monkeypatch.delenv('WEB_SEARCH', raising=False)
    seen: list = []

    async def first_poll(telegram, offset, deps, store):
        kept = bot.SqliteConversationStore(':memory:')  # main() closes its store when it stops: keep what it held
        store.db.backup(kept.db)
        seen.append(kept)
        raise Stop

    monkeypatch.setattr(bot, 'poll_once', first_poll)
    with pytest.raises(Stop):
        asyncio.run(bot.main())
    assert len(seen) == 1 and asyncio.run(seen[0].read_records()) == [], 'since 3b: a new database holds no conversation'


# ---------- part 1: /new starts a fresh conversation ----------


def test_new_starts_a_fresh_conversation():
    telegram, script = FakeTelegram(), Script(final('one'), final('two'))
    telegram.user_sends('My door code is 4821.')
    telegram.user_sends('/new')
    telegram.user_sends('What is my door code?')

    poll(telegram, script)

    assert len(script.requests) == 2, '/new itself is not sent to the model'
    assert len(script.prompts(1)) == 1, 'after /new the next request holds only the new message'
    assert script.replies(1) == [], "and none of the bot's earlier replies"


def test_new_is_answered_without_a_model_request():
    telegram, script = FakeTelegram(), Script(final('never used'))
    telegram.user_sends('/new')

    poll(telegram, script)

    assert script.requests == [], '/new cost a model request'
    assert len(telegram.sent) == 1 and telegram.sent[0]['chat_id'] == OWNER, 'say that a new conversation started'
    assert telegram.sent[0]['text'].strip()


def test_new_only_ends_the_conversation_of_its_own_chat():
    telegram, script = FakeTelegram(), Script(final('one'), final('two'), final('three'))
    telegram.user_sends('My door code is 4821.', chat_id=OWNER)
    telegram.user_sends('hello', chat_id=STRANGER)
    telegram.user_sends('/new', chat_id=STRANGER)
    telegram.user_sends('What is my door code?', chat_id=OWNER)

    poll(telegram, script)

    assert any('4821' in prompt for prompt in script.prompts(2)), "/new in one chat ended another chat's conversation"


def test_a_strangers_new_does_nothing(monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setattr(bot, 'OWNER_ID', OWNER, raising=False)
    telegram, script = FakeTelegram(), Script(final('one'), final('two'))
    telegram.user_sends('My door code is 4821.')
    telegram.user_sends('/new', chat_id=STRANGER)
    telegram.user_sends('What is my door code?')

    poll(telegram, script)

    assert [m['chat_id'] for m in telegram.sent] == [OWNER, OWNER], 'a stranger got an answer'
    assert any('4821' in prompt for prompt in script.prompts(1))


def test_only_a_message_that_is_exactly_new_is_the_command():
    telegram, script = FakeTelegram(), Script(final('one'), final('two'))
    telegram.user_sends('My door code is 4821.')
    telegram.user_sends('What does /new do?')

    poll(telegram, script)

    assert len(script.requests) == 2, 'a question about /new is an ordinary message'
    assert any('4821' in prompt for prompt in script.prompts(1)), 'and it does not end the conversation'


# ---------- part 2: every message says when it was sent ----------


def test_a_message_starts_with_the_time_it_was_sent():
    telegram, script = FakeTelegram(), Script(final('Hello.'))
    telegram.user_sends('hello', date=FRIDAY_9AM)

    poll(telegram, script)

    assert script.prompts(0) == ['[Friday 2026-12-04 09:30] hello'], 'the time Telegram reports, in the format now() uses'


def test_the_time_is_written_in_the_owners_time_zone():
    telegram, script = FakeTelegram(), Script(final('Hello.'))
    telegram.user_sends('hello', date=FRIDAY_9AM)

    poll(telegram, script, deps=make_deps(tz=SHANGHAI))

    assert script.prompts(0) == ['[Saturday 2026-12-05 01:30] hello']


def test_an_earlier_message_keeps_its_own_time():
    """Sent on Thursday, followed up on Friday: the model can see that "tomorrow" was said a day ago."""
    telegram, script = FakeTelegram(), Script(final('I will remind you at 3pm.'), final('Moved to 4pm.'))
    telegram.user_sends('Remind me to call the dentist tomorrow at 3pm.', date=THURSDAY_3PM)
    telegram.user_sends('Make it 4pm instead.', date=FRIDAY_9AM)

    poll(telegram, script)

    assert script.prompts(1) == [
        '[Thursday 2026-12-03 15:00] Remind me to call the dentist tomorrow at 3pm.',
        '[Friday 2026-12-04 09:30] Make it 4pm instead.',
    ]


def test_the_model_is_told_what_the_brackets_are():
    telegram, script = FakeTelegram(), Script(final('Hello.'))
    telegram.user_sends('hello', date=FRIDAY_9AM)

    poll(telegram, script)

    instructions = script.requests[0][-1].instructions or ''
    assert 'bracket' in instructions.lower(), 'say in the instructions that each message starts with its time, in square brackets'
