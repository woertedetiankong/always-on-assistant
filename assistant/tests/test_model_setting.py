"""The model is a setting (product work, 2026-12-03; episode 14a explains it later).

MODEL=provider:name picks the model. Unset or empty, the bot uses the course's Gemini model.
A model that cannot search the web itself gets no search tool, instead of failing on every message.
"""

import os
import subprocess
import sys
from pathlib import Path

import pytest
from fake_deps import make_deps
from pydantic_ai import WebSearchTool
from pydantic_ai.messages import ModelMessage, ModelResponse, ToolCallPart
from pydantic_ai.models.function import AgentInfo, FunctionModel
from pydantic_ai.native_tools import AbstractNativeTool

import bot

ASSISTANT = Path(__file__).parent.parent


def start(model: str | None) -> subprocess.CompletedProcess[str]:
    """Import bot.py in a fresh Python, as starting the bot does, and print the model it chose."""
    env = {k: v for k, v in os.environ.items() if k != 'MODEL'} | {'GOOGLE_API_KEY': 'placeholder', 'PYDANTIC_AI_NO_BANNER': '1'}
    if model is not None:
        env['MODEL'] = model
    code = 'import bot; m = bot.agent.model; print(type(m).__name__, m.model_name)'
    return subprocess.run([sys.executable, '-c', code], cwd=ASSISTANT, env=env, capture_output=True, text=True)


@pytest.mark.parametrize('model', [None, ''])
def test_without_the_setting_the_model_is_the_courses(model: str | None):
    assert start(model).stdout.split() == ['GoogleModel', 'gemini-3.8-flash']


def test_the_setting_picks_the_model():
    assert start('google:gemini-3.8-pro').stdout.split() == ['GoogleModel', 'gemini-3.8-pro']
    assert start('test').stdout.split() == ['TestModel', 'test']


def test_an_unknown_model_stops_the_bot_at_start():
    result = start('nonsense')
    assert result.returncode != 0
    assert 'Unknown model: nonsense' in result.stderr


class NoSearchModel(FunctionModel):
    """A stand-in for a model whose provider has no web search, as most OpenAI-compatible ones are."""

    @classmethod
    def supported_native_tools(cls) -> frozenset[type[AbstractNativeTool]]:
        return frozenset()


def run(model_class: type[FunctionModel], web_search: bool = True) -> list[AbstractNativeTool]:
    """One run on a stand-in model. Returns the native tools that the model request carried."""
    seen: list[AgentInfo] = []

    def script(messages: list[ModelMessage], info: AgentInfo) -> ModelResponse:
        seen.append(info)
        return ModelResponse(parts=[ToolCallPart(info.output_tools[0].name, {'kind': 'chat', 'text': 'Hello.'})])

    result = bot.agent.run_sync('Hi', deps=make_deps(web_search=web_search), model=model_class(script))
    assert result.output.text == 'Hello.'
    return list(seen[0].model_request_parameters.native_tools)


def test_a_model_with_search_gets_the_search_tool():
    assert [type(tool) for tool in run(FunctionModel)] == [WebSearchTool]


def test_a_model_without_search_still_answers_and_gets_no_search_tool():
    assert run(NoSearchModel) == []


def test_the_owners_switch_still_wins():
    assert run(FunctionModel, web_search=False) == []


def test_has_web_search_reads_the_model():
    answer = lambda messages, info: ModelResponse(parts=[])  # noqa: E731
    assert bot.has_web_search(FunctionModel(answer))
    assert not bot.has_web_search(NoSearchModel(answer))


def test_the_recorded_failure_on_a_chat_completions_model_is_gone():
    """Recorded on 2026-12-03 with the 2c bot on qwen3.7-flash: every message ended in 0.03 s with
    `UserError: WebSearchTool is not supported with OpenAIChatModel`, before any request was sent.

    Here the same model class is built with a placeholder key and a stand-in for the provider's server,
    so the real request-building code runs and nothing leaves the machine. Needs `uv sync --extra openai`.
    """
    pytest.importorskip('openai')
    httpx2 = pytest.importorskip('httpx2')  # the client the openai package is built on
    import json

    from pydantic_ai import models
    from pydantic_ai.models.openai import OpenAIChatModel
    from pydantic_ai.providers.alibaba import AlibabaProvider

    bodies: list[dict] = []

    def server(request):
        bodies.append(json.loads(request.content))
        call = {'id': 'call_1', 'type': 'function', 'function': {'name': 'final_result', 'arguments': '{"kind": "chat", "text": "Hello."}'}}
        return httpx2.Response(200, json={
            'id': 'chatcmpl-1', 'object': 'chat.completion', 'created': 0, 'model': 'qwen3.7-flash',
            'choices': [{'index': 0, 'finish_reason': 'tool_calls', 'message': {'role': 'assistant', 'content': None, 'tool_calls': [call]}}],
            'usage': {'prompt_tokens': 1, 'completion_tokens': 1, 'total_tokens': 2},
        })

    client = httpx2.AsyncClient(transport=httpx2.MockTransport(server))
    model = OpenAIChatModel('qwen3.7-flash', provider=AlibabaProvider(api_key='placeholder', http_client=client))
    assert not bot.has_web_search(model)
    with models.override_allow_model_requests(True):  # the "server" is the function above
        result = bot.agent.run_sync('Hi', deps=make_deps(web_search=True), model=model)
    assert result.output.text == 'Hello.'
    sent = [tool['function']['name'] for tool in bodies[0]['tools']]
    assert sorted(sent) == ['final_result', 'find_free_time', 'list_events', 'read_email', 'search_email']
    assert all(tool['type'] == 'function' for tool in bodies[0]['tools'])
