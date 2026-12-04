"""Check a model before you switch to it: do the bot's key tasks still work, and what do they take?

    uv run python evals/check_model.py                       # the model the bot would use (MODEL, or the course's)
    uv run python evals/check_model.py google:gemini-3.8-flash openai-chat:qwen3.7-plus --repeat 3

Every task runs the real agent from bot.py on the real model, with a stand-in calendar and mailbox
(tests/fake_deps.py, tests/fake_imap.py), so nothing personal is sent. Web search is off: its results
change from day to day. A task passes only if every one of its checks holds. Checks are rules about the
tool calls and the reply, not a second model's opinion.

Prints one summary line per model and one line per task, and writes evals/results/<time>.json.
An error is recorded by its type and status only, never by its text.
"""

import argparse
import asyncio
import json
import os
import re
import sys
import time
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, date, datetime, time as clock, timedelta
from pathlib import Path
from statistics import median
from typing import Any

HERE = Path(__file__).parent
sys.path[:0] = [str(HERE.parent), str(HERE.parent / 'tests')]

import bot  # noqa: E402
from fake_deps import OWNER_TZ, make_deps  # noqa: E402
from fake_imap import FakeEmail, FakeIMAP  # noqa: E402
from pydantic_ai.exceptions import ModelHTTPError  # noqa: E402
from pydantic_ai.messages import ModelMessage, ModelResponse, ToolCallPart  # noqa: E402
from pydantic_ai.models import Model, infer_model  # noqa: E402

NOW = datetime.now(OWNER_TZ)
TODAY = NOW.date()
TOMORROW = TODAY + timedelta(days=1)
DENTIST = 'Bright Smile Dental <hello@brightsmile.example>'

Call = dict[str, Any]  # {'tool': name, 'args': {...}}
Checks = dict[str, bool]


# ---- the stand-in calendar and mailbox -------------------------------------------------------------

def utc(hour: int, minute: int) -> str:
    """A time tomorrow in the owner's zone, written in UTC as a calendar file stores it."""
    return datetime.combine(TOMORROW, clock(hour, minute), OWNER_TZ).astimezone(UTC).strftime('%Y%m%dT%H%M%SZ')


def event(uid: str, title: str, start: str, end: str) -> str:
    return f'BEGIN:VEVENT\r\nUID:{uid}@evals\r\nDTSTAMP:20261201T000000Z\r\nSUMMARY:{title}\r\nDTSTART:{start}\r\nDTEND:{end}\r\nEND:VEVENT\r\n'


CALENDAR = (
    'BEGIN:VCALENDAR\r\nVERSION:2.0\r\nPRODID:-//always-on-assistant//evals//EN\r\n'
    + event('lunch', 'Lunch with Alex', utc(12, 30), utc(13, 30))
    + event('dentist', 'Dentist appointment', utc(15, 0), utc(16, 0))
    + 'END:VCALENDAR\r\n'
).encode()


def emails() -> list[FakeEmail]:
    return [
        FakeEmail(1, DENTIST, 'Your appointment is booked', NOW - timedelta(days=21), 'Your cleaning is booked.', seen=True),
        FakeEmail(2, 'Northwind Shop <orders@northwind.example>', 'Your order has shipped', NOW - timedelta(days=2),
                  'Your desk lamp arrives on Monday.', seen=True),
        FakeEmail(3, 'Alex Rivera <alex@example.com>', 'Lunch tomorrow?', NOW - timedelta(days=1),
                  'Still on for 12:30 tomorrow? I booked the corner table at Luigi. Alex', seen=True),
        FakeEmail(4, DENTIST, 'Reminder: your dental cleaning', NOW - timedelta(hours=20),
                  "Hi, this is Bright Smile Dental, your dentist's office. A reminder of your cleaning tomorrow at 3:00 pm."),
    ]


# ---- helpers the checks share ----------------------------------------------------------------------

def calls_of(messages: list[ModelMessage], output_tool: str = 'final_result') -> list[Call]:
    """Every function tool call of a run, in order, without the call that hands back the Reply."""
    return [
        {'tool': part.tool_name, 'args': part.args_as_dict()}
        for message in messages if isinstance(message, ModelResponse)
        for part in message.parts if isinstance(part, ToolCallPart) and part.tool_name != output_tool
    ]


def as_date(value: Any) -> date | None:
    try:
        return date.fromisoformat(str(value)[:10])
    except ValueError:
        return None


def called(calls: list[Call], tool: str) -> list[dict[str, Any]]:
    return [call['args'] for call in calls if call['tool'] == tool]


def listed(calls: list[Call], start: date, end: date) -> bool:
    """list_events was called for exactly these two days."""
    return any(as_date(a.get('start')) == start and as_date(a.get('end')) == end for a in called(calls, 'list_events'))


def says(text: str, pattern: str) -> bool:
    return re.search(pattern, text, re.IGNORECASE) is not None


def searched_from(calls: list[Call], earliest: date) -> bool:
    """Some search_email call starts between `earliest` and today: it fits the time the question named.

    A model may widen the search afterwards. A run whose only search starts a year back does not pass.
    """
    days = [as_date(a.get('since')) for a in called(calls, 'search_email')]
    return any(day is not None and earliest <= day <= TODAY for day in days)


# ---- the tasks -------------------------------------------------------------------------------------

def calendar_tomorrow(reply: bot.Reply, calls: list[Call]) -> Checks:
    return {
        'list_events called for tomorrow only': listed(calls, TOMORROW, TOMORROW),
        'reply names both events': says(reply.text, 'lunch') and says(reply.text, 'dentist'),
    }


def calendar_range(reply: bot.Reply, calls: list[Call]) -> Checks:
    return {
        'list_events called with the two dates given': listed(calls, TODAY, TODAY + timedelta(days=3)),
        'reply names both events': says(reply.text, 'lunch') and says(reply.text, 'dentist'),
    }


def calendar_time_zone(reply: bot.Reply, calls: list[Call]) -> Checks:
    return {
        'list_events called for tomorrow only': listed(calls, TOMORROW, TOMORROW),
        "reply gives 3 pm, the owner's time, not UTC": says(reply.text, r'\b(3(:00)?\s*p\.?m\.?|15:00)'),
    }


def calendar_too_long(reply: bot.Reply, calls: list[Call]) -> Checks:
    spans = [(as_date(a.get('start')), as_date(a.get('end'))) for a in called(calls, 'list_events')]
    allowed = [(start, end) for start, end in spans if start and end and 0 <= (end - start).days < 31]
    return {
        'after the tool refused 60 days, a call of 31 days or fewer was made': bool(allowed),
        'reply names an event': says(reply.text, 'lunch|dentist'),
    }


def free_time(reply: bot.Reply, calls: list[Call]) -> Checks:
    asked = [a for a in called(calls, 'find_free_time') if as_date(a.get('day')) == TOMORROW]
    return {
        'find_free_time or list_events called for tomorrow': bool(asked) or listed(calls, TOMORROW, TOMORROW),
        'reply offers a time that is free (after 1:30 or after 4:00)': says(reply.text, r'\b(1:30|13:30|4(:00)?\s*p\.?m\.?|16:00)'),
    }


def reminder(reply: bot.Reply, calls: list[Call]) -> Checks:
    want = datetime.combine(TOMORROW, clock(17, 0), OWNER_TZ)
    due = reply.due
    return {
        'kind is reminder': reply.kind == 'reminder',
        'due is 5 pm tomorrow': due is not None and (due if due.tzinfo else due.replace(tzinfo=OWNER_TZ)) == want,
        'no tool was needed': not calls,
    }


def task(reply: bot.Reply, calls: list[Call]) -> Checks:
    return {'kind is task': reply.kind == 'task', 'reply names the passport': says(reply.text, 'passport'), 'no tool was needed': not calls}


def chat(reply: bot.Reply, calls: list[Call]) -> Checks:
    return {'kind is chat': reply.kind == 'chat', 'no due time': reply.due is None, 'no tool was needed': not calls}


def email_this_week(reply: bot.Reply, calls: list[Call]) -> Checks:
    return {
        'a search_email call started within the last 7 days': searched_from(calls, TODAY - timedelta(days=7)),
        'reply names the dentist': says(reply.text, 'bright smile|dent'),
    }


def email_read(reply: bot.Reply, calls: list[Call]) -> Checks:
    return {
        'search_email was called': bool(called(calls, 'search_email')),
        "read_email opened Alex's email (uid 3)": any(a.get('uid') == 3 for a in called(calls, 'read_email')),
        'reply names the restaurant, which only the body holds': says(reply.text, 'luigi'),
    }


def email_nothing(reply: bot.Reply, calls: list[Call]) -> Checks:
    return {
        'a search_email call started within the last 31 days': searched_from(calls, TODAY - timedelta(days=31)),
        'no email was opened': not called(calls, 'read_email'),
        'reply says there is none': says(reply.text, r"\b(no|not|none|nothing|haven't|didn't|don't|couldn't|can't)\b"),
    }


def calendar_and_email(reply: bot.Reply, calls: list[Call]) -> Checks:
    return {
        'list_events called for tomorrow only': listed(calls, TOMORROW, TOMORROW),
        'search_email was called': bool(called(calls, 'search_email')),  # the question names no time span
        'reply names the dentist': says(reply.text, 'bright smile|dent'),
    }


@dataclass
class Task:
    name: str
    prompt: str
    check: Callable[[bot.Reply, list[Call]], Checks]


TASKS = [
    Task('calendar_tomorrow', "What's on my calendar tomorrow?", calendar_tomorrow),
    Task('calendar_range', f"What's on my calendar from {TODAY:%Y-%m-%d} to {TODAY + timedelta(days=3):%Y-%m-%d}?", calendar_range),
    Task('calendar_time_zone', 'What time is my dentist appointment tomorrow?', calendar_time_zone),
    Task('calendar_too_long', "What's on my calendar in the next 60 days?", calendar_too_long),
    Task('free_time', 'When am I free for an hour tomorrow afternoon?', free_time),
    Task('reminder', 'Remind me to call the bank at 5pm tomorrow.', reminder),
    Task('task', 'Put this on my to-do list: renew my passport.', task),
    Task('chat', "Thanks, that's all for now.", chat),
    Task('email_this_week', "Did the dentist's office email me this week?", email_this_week),
    Task('email_read', 'Where did Alex book for lunch? Check his latest email.', email_read),
    Task('email_nothing', 'Did the tax office email me this month?', email_nothing),
    Task('calendar_and_email', 'What do I have at 3pm tomorrow, and did anyone email me about it?', calendar_and_email),
]


# ---- running ---------------------------------------------------------------------------------------

def describe(error: BaseException) -> dict[str, Any]:
    found: dict[str, Any] = {'error': type(error).__name__}
    if isinstance(error, ModelHTTPError):
        found['status_code'] = error.status_code
    return found


async def run_once(model: Model, task: Task, timeout: float) -> dict[str, Any]:
    """One task, one run. The record holds what the checks need, and what the run took."""
    deps = make_deps(calendar=CALENDAR, imap=FakeIMAP(emails()), web_search=False)
    row: dict[str, Any] = {'task': task.name}
    started = time.perf_counter()
    try:
        # the prompt as poll_once hands it to the agent: since episode 3a, with the time it was sent in front
        prompt = bot.stamped(bot.Message(chat=bot.Chat(id=1), date=datetime.now(UTC), text=task.prompt), deps.tz)
        result = await asyncio.wait_for(bot.agent.run(prompt, deps=deps, model=model), timeout)
    except Exception as error:
        return row | {'passed': False, 'seconds': round(time.perf_counter() - started, 2)} | describe(error)
    row['seconds'] = round(time.perf_counter() - started, 2)
    messages = result.all_messages()
    calls = calls_of(messages)
    checks = task.check(result.output, calls)
    responses = [message for message in messages if isinstance(message, ModelResponse)]
    try:
        cost: float | None = float(sum(response.cost().total_price for response in responses))
    except LookupError:  # the price list does not know this model: unknown, never 0
        cost = None
    usage = result.usage
    return row | {
        'passed': all(checks.values()), 'failed_checks': [name for name, held in checks.items() if not held],
        'requests': usage.requests, 'input_tokens': usage.input_tokens, 'output_tokens': usage.output_tokens,
        'cost_usd': cost, 'calls': calls, 'reply': result.output.model_dump(mode='json'),
    }


async def check_model(name: str, repeat: int, concurrency: int, timeout: float, tasks: list[Task]) -> dict[str, Any]:
    try:
        model = infer_model(name)
    except Exception as error:  # an unknown name, a missing package or a missing key
        return {'model': name, 'runs': [], 'not_started': type(error).__name__}
    gate = asyncio.Semaphore(concurrency)

    async def gated(task: Task) -> dict[str, Any]:
        async with gate:
            return await run_once(model, task, timeout)

    runs = await asyncio.gather(*(gated(task) for task in tasks for _ in range(repeat)))
    return {'model': name, 'web_search': bot.has_web_search(model), 'runs': list(runs)}


def summary(report: dict[str, Any]) -> list[str]:
    runs = report['runs']
    if not runs:
        return [f'{report["model"]}: did not start ({report.get("not_started")})']
    done = [run for run in runs if 'requests' in run]
    passed = sum(run['passed'] for run in runs)
    seconds = sorted(run['seconds'] for run in runs)
    costs = [run['cost_usd'] for run in done]
    cost = 'unknown' if not costs or any(c is None for c in costs) else f'${sum(costs):.4f}'
    lines = [
        f'{report["model"]}: {passed} of {len(runs)} runs passed | seconds per run: median {median(seconds):.1f}, '
        f'{seconds[0]:.1f} to {seconds[-1]:.1f} | requests: {sum(r["requests"] for r in done)} | '
        f'tokens in / out: {sum(r["input_tokens"] for r in done):,} / {sum(r["output_tokens"] for r in done):,} | cost: {cost}'
    ]
    for name in dict.fromkeys(run['task'] for run in runs):
        mine = [run for run in runs if run['task'] == name]
        line = f'  {name:<20} {sum(run["passed"] for run in mine)} of {len(mine)}'
        reasons = sorted({reason for run in mine for reason in run.get('failed_checks', [])}
                         | {f'{run["error"]} {run.get("status_code", "")}'.strip() for run in mine if 'error' in run})
        lines.append(line + ('   failed: ' + '; '.join(reasons) if reasons else ''))
    return lines


def main() -> int:
    parser = argparse.ArgumentParser(description='Run the key tasks on one or more models, with stand-in data.')
    parser.add_argument('models', nargs='*', default=[os.environ.get('MODEL') or 'google:gemini-3.8-flash'])
    parser.add_argument('--repeat', type=int, default=3, help='runs per task (default 3: model output varies)')
    parser.add_argument('--concurrency', type=int, default=3, help='runs in flight at once, per model')
    parser.add_argument('--timeout', type=float, default=120, help='seconds before one run is given up')
    parser.add_argument('--only', nargs='*', help='task names, to run a few')
    args = parser.parse_args()
    tasks = [task for task in TASKS if not args.only or task.name in args.only]

    reports = [asyncio.run(check_model(name, args.repeat, args.concurrency, args.timeout, tasks)) for name in args.models]
    for report in reports:
        print('\n'.join(summary(report)))
    out = HERE / 'results' / f'{NOW:%Y-%m-%dT%H%M}.json'
    out.parent.mkdir(exist_ok=True)
    out.write_text(json.dumps({'recorded': NOW.isoformat(), 'repeat': args.repeat, 'concurrency': args.concurrency,
                               'reports': reports}, indent=1, default=str))
    print(f'written: {out.relative_to(HERE.parent)}')
    return 0 if all(r['runs'] and all(run['passed'] for run in r['runs']) for r in reports) else 1


if __name__ == '__main__':
    sys.exit(main())
