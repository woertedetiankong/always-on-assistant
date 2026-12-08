"""A Deps made of stand-ins, for tests: a calendar served from memory and a fake IMAP server.

Since episode 2b the tools get what they need from `ctx.deps`, so a test hands in a Deps of its own
instead of swapping functions inside bot.py.
"""

from __future__ import annotations

import dataclasses
from datetime import tzinfo
from zoneinfo import ZoneInfo

import httpx
from fake_imap import FOLDER, OWNER, PASSWORD, FakeIMAP
from pydantic_ai import RunContext
from pydantic_ai.models.test import TestModel
from pydantic_ai.usage import RunUsage

import bot

CALENDAR_URL = 'https://calendar.fake/private-key/basic.ics'
NO_EVENTS = b'BEGIN:VCALENDAR\r\nVERSION:2.0\r\nPRODID:-//always-on-assistant//test//EN\r\nEND:VCALENDAR\r\n'
OWNER_TZ = ZoneInfo('America/Los_Angeles')


def make_deps(
    calendar: bytes = NO_EVENTS, imap: FakeIMAP | None = None, tz: tzinfo = OWNER_TZ, web_search: bool = True
) -> bot.Deps:
    """The calendar is only served at CALENDAR_URL. `tz` is used once Deps has a `tz` field (2b, part 2),
    `web_search` once it has a `web_search` field (2c, part 2)."""

    def serve(request: httpx.Request) -> httpx.Response:
        if str(request.url) != CALENDAR_URL:
            return httpx.Response(404)
        return httpx.Response(200, content=calendar)

    http = httpx.AsyncClient(transport=httpx.MockTransport(serve))
    mailbox = bot.Mailbox('imap.fake', OWNER, PASSWORD, FOLDER, connect=(imap or FakeIMAP([])).connect)
    fields = {f.name for f in dataclasses.fields(bot.Deps)}
    extra = {name: value for name, value in (('tz', tz), ('web_search', web_search)) if name in fields}
    return bot.Deps(http=http, calendar_url=CALENDAR_URL, mailbox=mailbox, **extra)


def fresh_store() -> bot.SqliteConversationStore:
    """Since episode 3b: an empty conversation store, in memory, as a bot that never ran has."""
    return bot.SqliteConversationStore(':memory:')


def context(deps: bot.Deps) -> RunContext[bot.Deps]:
    """What a run hands a tool, for calling the tool directly in a test."""
    return RunContext(deps=deps, model=TestModel(), usage=RunUsage())
