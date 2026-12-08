"""Test setup for the course assignments: no API key, and no request may reach a real model."""

import os

# bot.py names a Google model, which looks for a key when the agent is created.
# The tests replace the model with a stand-in, so a placeholder is enough.
os.environ.setdefault('GOOGLE_API_KEY', 'placeholder-tests-make-no-request')

from pydantic_ai import models  # noqa: E402

models.ALLOW_MODEL_REQUESTS = False

import pytest  # noqa: E402


@pytest.fixture(autouse=True)
def database_in_a_temporary_folder(tmp_path, monkeypatch):
    """Since episode 3b main() opens a SQLite file: a test that runs main() gets a new one, never the real one."""
    monkeypatch.setenv('ASSISTANT_DB', str(tmp_path / 'assistant.db'))


@pytest.fixture(autouse=True)
def close_the_stores_a_test_opened(monkeypatch):
    """Since episode 3b tests open conversation stores; each one is closed when its test ends."""
    import bot

    opened = []
    real_init = bot.SqliteConversationStore.__init__

    def init(self, *args, **kwargs):
        real_init(self, *args, **kwargs)
        opened.append(self)

    monkeypatch.setattr(bot.SqliteConversationStore, '__init__', init)
    yield
    for store in opened:
        store.close()
