"""evals/check_model.py's checks, with a stand-in model: a right run passes, one wrong call fails."""

import asyncio
import sys
from datetime import timedelta
from pathlib import Path

from pydantic_ai.messages import ModelMessage, ModelResponse, ToolCallPart, ToolReturnPart
from pydantic_ai.models.function import AgentInfo, FunctionModel

sys.path.insert(0, str(Path(__file__).parent.parent / 'evals'))

import check_model  # noqa: E402

TASKS = {task.name: task for task in check_model.TASKS}


def scripted(tool: str, args: dict, text: str) -> FunctionModel:
    """A model that makes one tool call, then hands back a chat Reply with `text`."""

    def script(messages: list[ModelMessage], info: AgentInfo) -> ModelResponse:
        answered = any(isinstance(part, ToolReturnPart) for message in messages for part in message.parts)
        if not answered:
            return ModelResponse(parts=[ToolCallPart(tool, args)])
        return ModelResponse(parts=[ToolCallPart(info.output_tools[0].name, {'kind': 'chat', 'text': text})])

    return FunctionModel(script)


def run(task: str, model: FunctionModel) -> dict:
    return asyncio.run(check_model.run_once(model, TASKS[task], timeout=10))


def test_the_right_call_passes():
    day = check_model.TOMORROW.isoformat()
    row = run('calendar_tomorrow', scripted('list_events', {'start': day, 'end': day}, 'Lunch with Alex, then the dentist.'))
    assert row['passed'] and row['failed_checks'] == []
    assert row['requests'] == 2 and row['calls'] == [{'tool': 'list_events', 'args': {'start': day, 'end': day}}]


def test_the_prompt_is_sent_as_the_bot_sends_it():
    """Since 3a the bot puts the time a message was sent in front of it; the check does the same."""
    seen: list[str] = []

    def script(messages: list[ModelMessage], info: AgentInfo) -> ModelResponse:
        seen.extend(part.content for part in messages[0].parts if part.part_kind == 'user-prompt')
        return ModelResponse(parts=[ToolCallPart(info.output_tools[0].name, {'kind': 'chat', 'text': 'ok'})])

    run('chat', FunctionModel(script))
    prompt = TASKS['chat'].prompt
    assert seen and seen[0].endswith('] ' + prompt) and seen[0].startswith(f'[{check_model.NOW:%A %Y-%m-%d}')


def test_a_call_for_the_wrong_day_fails():
    day = check_model.TODAY.isoformat()
    row = run('calendar_tomorrow', scripted('list_events', {'start': day, 'end': day}, 'Lunch with Alex, then the dentist.'))
    assert not row['passed'] and row['failed_checks'] == ['list_events called for tomorrow only']


def test_this_week_does_not_mean_a_year_back():
    """Recorded on 2026-12-03: one model searched a year of mail for "this week", and a loose check let it pass."""
    year_back = (check_model.TODAY - timedelta(days=365)).isoformat()
    row = run('email_this_week', scripted('search_email', {'text': 'dentist', 'since': year_back}, 'Yes, Bright Smile Dental did.'))
    assert row['failed_checks'] == ['a search_email call started within the last 7 days']
    week_back = (check_model.TODAY - timedelta(days=6)).isoformat()
    assert run('email_this_week', scripted('search_email', {'text': 'dentist', 'since': week_back}, 'Yes, Bright Smile Dental did.'))['passed']


def test_an_unknown_price_is_unknown_not_zero():
    day = check_model.TOMORROW.isoformat()
    row = run('calendar_tomorrow', scripted('list_events', {'start': day, 'end': day}, 'Lunch and the dentist.'))
    assert row['cost_usd'] is None
    report = {'model': 'stand-in', 'runs': [row]}
    assert 'cost: unknown' in check_model.summary(report)[0]


def test_a_failed_run_is_recorded_by_its_type_only():
    def broken(messages: list[ModelMessage], info: AgentInfo) -> ModelResponse:
        raise RuntimeError('https://api.example/secret-token-in-the-address')

    row = run('chat', FunctionModel(broken))
    assert row['passed'] is False and row['error'] == 'RuntimeError'
    assert 'secret-token' not in str(row)


def test_a_model_that_cannot_start_is_reported():
    report = asyncio.run(check_model.check_model('nonsense', 1, 1, 10, check_model.TASKS[:1]))
    assert report == {'model': 'nonsense', 'runs': [], 'not_started': 'UserError'}
    assert check_model.summary(report) == ['nonsense: did not start (UserError)']
