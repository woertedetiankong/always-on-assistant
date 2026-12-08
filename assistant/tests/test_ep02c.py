"""Assignment for episode 2c: tell the owner what the bot searched for, and a setting to turn search off.

Run from the assistant folder:   uv run pytest tests/test_ep02c.py

No API key and no network are needed. The real search runs at Google; here a stand-in model plays
it: its answer holds the record of a search (a NativeToolCallPart with the queries and a
NativeToolReturnPart), shaped like the ones Gemini sent while this episode was made. With our Reply
as the output, Gemini's record had the queries but no sources, so the tests have none either.
The first five tests pass as soon as you have the code from the video. Parts 1 and 2 fail until
you change bot.py.
"""

import asyncio
from itertools import count

import pytest
from fake_deps import fresh_store, make_deps
from fake_telegram import FakeTelegram
from pydantic_ai import WebSearchTool
from pydantic_ai.messages import (
    ModelMessage,
    ModelMessagesTypeAdapter,
    ModelRequest,
    ModelResponse,
    ModelResponsePart,
    NativeToolCallPart,
    NativeToolReturnPart,
    ToolCallPart,
    ToolReturnPart,
)
from pydantic_ai.models.function import AgentInfo, FunctionModel
from pydantic_ai.usage import UsageLimits

import bot

QUESTION = 'Did the Lakers win last night?'
ids = count(1)


def search(*queries: str) -> list[ModelResponsePart]:
    """The record of one search, as Google sends it back inside the model's answer."""
    call_id = f'search_{next(ids)}'
    return [
        NativeToolCallPart('web_search', {'queries': list(queries)}, tool_call_id=call_id, provider_name='google-gla'),
        NativeToolReturnPart('web_search', {'search_suggestions': '<style>…</style>'}, tool_call_id=call_id, provider_name='google-gla'),
    ]


def call(name: str, args: dict) -> list[ModelResponsePart]:
    return [ToolCallPart(name, args, tool_call_id=f'call_{next(ids)}')]


def final(text: str) -> list[ModelResponsePart]:
    return [ToolCallPart('final', {'kind': 'chat', 'text': text}, tool_call_id=f'call_{next(ids)}')]


class Script:
    """A stand-in model that answers each request with the next step: a list of parts.
    A part named 'final' becomes a call of the output tool, which ends the run."""

    def __init__(self, *steps: list[ModelResponsePart]) -> None:
        self.steps = list(steps)
        self.requests: list[list[ModelMessage]] = []
        self.infos: list[AgentInfo] = []

    def __call__(self, messages: list[ModelMessage], info: AgentInfo) -> ModelResponse:
        self.requests.append(list(messages))
        self.infos.append(info)
        step = self.steps[min(len(self.requests), len(self.steps)) - 1]
        output = info.output_tools[0].name
        parts = [
            ToolCallPart(output, p.args, tool_call_id=p.tool_call_id) if isinstance(p, ToolCallPart) and p.tool_name == 'final' else p
            for p in step
        ]
        return ModelResponse(parts=parts)

    def native_tools(self, request: int = 0) -> list:
        return list(self.infos[request].model_request_parameters.native_tools)


def run(script: Script, deps: bot.Deps | None = None, prompt: str = QUESTION):
    with bot.agent.override(model=FunctionModel(script)):
        return bot.agent.run_sync(prompt, deps=deps or make_deps(), usage_limits=UsageLimits(request_limit=10))


def poll(telegram: FakeTelegram, script: Script) -> None:
    """Run bot.poll_once once against the stand-ins."""

    async def go() -> None:
        async with telegram.client() as client:
            with bot.agent.override(model=FunctionModel(script)):
                await bot.poll_once(client, 0, make_deps(), fresh_store())  # since 3b: an empty conversation store

    asyncio.run(go())


@pytest.fixture(autouse=True)
def no_owner(monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setattr(bot, 'OWNER_ID', None, raising=False)


# ---------- already true after the video ----------


def test_the_model_is_offered_web_search_beside_the_function_tools():
    script = Script(final('Hi.'))
    run(script)

    assert [type(t) for t in script.native_tools()] == [WebSearchTool], 'the request carries one native tool: the search'
    names = [t.name for t in script.infos[0].function_tools]
    assert 'web_search' not in names, 'the search is not one of our function tools: our code never runs it'
    assert {'list_events', 'search_email'} <= set(names)


def test_a_search_and_its_answer_take_one_request():
    script = Script(search('Lakers game November 27 2026') + final('No, the Lakers lost 99-96.'))
    result = run(script)

    assert result.output.text == 'No, the Lakers lost 99-96.'
    assert result.usage.requests == 1, 'the search happened inside the one model request'
    returns = [p for m in result.new_messages() if isinstance(m, ModelRequest) for p in m.parts if isinstance(p, ToolReturnPart)]
    assert [p.tool_name for p in returns] == ['final_result'], 'our side ran no tool for the search'


def test_the_record_of_the_search_is_kept_in_the_history():
    script = Script(search('Lakers game November 27 2026', 'Lakers game last night') + final('No.'))
    result = run(script)

    stored = ModelMessagesTypeAdapter.validate_json(ModelMessagesTypeAdapter.dump_json(result.all_messages()))
    calls = [p for m in stored if isinstance(m, ModelResponse) for p in m.parts if isinstance(p, NativeToolCallPart)]
    assert [c.args_as_dict()['queries'] for c in calls] == [['Lakers game November 27 2026', 'Lakers game last night']]
    assert any(isinstance(p, NativeToolReturnPart) for m in stored if isinstance(m, ModelResponse) for p in m.parts)


def test_a_search_and_a_calendar_call_in_one_answer():
    script = Script(
        search('Lakers schedule November 29 2026') + call('list_events', {'start': '2026-11-29', 'end': '2026-11-29'}),
        final('Yes, you are free.'),
    )
    result = run(script, prompt='Is there a Lakers game on Sunday, and do I have time to watch it?')

    assert result.usage.requests == 2, 'the calendar call needs the trip back; the search did not'
    sent_back = [p for p in script.requests[1][-1].parts if isinstance(p, ToolReturnPart)]
    assert [p.tool_name for p in sent_back] == ['list_events'], 'only our own tool sends a result back'


def test_an_answer_without_a_search_is_sent_as_before():
    telegram = FakeTelegram()
    telegram.user_sends('Hi there')
    poll(telegram, Script(final('Hello!')))

    assert [m['text'] for m in telegram.sent] == ['Hello!']


# ---------- part 1: tell the owner what the bot searched for ----------


def test_searches_lists_each_query_once_in_order():
    script = Script(
        search('Lakers game November 27 2026', 'Lakers game last night') + call('list_events', {'start': '2026-11-27', 'end': '2026-11-27'}),
        search('Lakers game last night', 'Lakers Spurs score') + final('No.'),
    )
    result = run(script)

    assert bot.searches(result.new_messages()) == ['Lakers game November 27 2026', 'Lakers game last night', 'Lakers Spurs score']


def test_searches_is_empty_when_only_our_own_tools_ran():
    script = Script(call('search_email', {'text': 'Lakers'}), final('Nothing in your email.'))
    result = run(script)

    assert bot.searches(result.new_messages()) == []


def test_the_reply_says_what_was_searched():
    telegram = FakeTelegram()
    telegram.user_sends(QUESTION)
    poll(telegram, Script(search('Lakers game November 27 2026', 'Lakers game last night') + final('No, the Lakers lost 99-96.')))

    assert [m['text'] for m in telegram.sent] == [
        'No, the Lakers lost 99-96.\n\nSearched: Lakers game November 27 2026; Lakers game last night'
    ]


# ---------- part 2: a setting that turns the search off ----------


def test_with_search_off_the_model_is_not_offered_it():
    script = Script(final('I cannot look that up.'))
    run(script, make_deps(web_search=False))

    assert script.native_tools() == [], 'with WEB_SEARCH=off the request carries no native tool'
    assert 'list_events' in [t.name for t in script.infos[0].function_tools], 'our own tools stay'


class Stop(Exception):
    pass


def deps_main_makes(monkeypatch: pytest.MonkeyPatch, web_search: str | None) -> bot.Deps:
    """Run main() with every other setting present, and stop it at its first poll: no network."""
    for name in ('TELEGRAM_BOT_TOKEN', 'CALENDAR_ICS_URL', 'IMAP_HOST', 'IMAP_USER', 'IMAP_PASSWORD', 'IMAP_FOLDER'):
        monkeypatch.setenv(name, 'set-for-this-test')
    monkeypatch.setenv('TIME_ZONE', 'UTC')
    if web_search is None:
        monkeypatch.delenv('WEB_SEARCH', raising=False)
    else:
        monkeypatch.setenv('WEB_SEARCH', web_search)
    seen: list[bot.Deps] = []

    async def first_poll(telegram, offset, deps, *since_3a):
        seen.append(deps)
        raise Stop

    monkeypatch.setattr(bot, 'poll_once', first_poll)
    with pytest.raises(Stop):
        asyncio.run(bot.main())
    return seen[0]


def test_main_reads_web_search_off(monkeypatch: pytest.MonkeyPatch):
    assert getattr(deps_main_makes(monkeypatch, 'off'), 'web_search', None) is False


def test_search_is_on_when_the_setting_is_left_out(monkeypatch: pytest.MonkeyPatch):
    assert getattr(deps_main_makes(monkeypatch, None), 'web_search', None) is True


def test_a_wrong_value_stops_the_bot_at_start(monkeypatch: pytest.MonkeyPatch):
    with pytest.raises(ValueError, match='WEB_SEARCH'):
        deps_main_makes(monkeypatch, 'maybe')
