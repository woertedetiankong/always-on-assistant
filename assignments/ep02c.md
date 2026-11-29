[中文](ep02c.zh.md) · [Watch the episode](https://buildautonomy.dev/courses/pydantic-ai/ep02c)

*EPISODE 2c · ASSIGNMENT*

# Tell the owner what it searched for, and a setting to turn search off

The bot from the video can search the web with one line, capabilities=[WebSearch()]. Google runs the search inside the model request; what comes back is a record in the run's messages: a NativeToolCallPart with the queries, and a NativeToolReturnPart. With our Reply as the output, Gemini sent no sources, and the framework's usage counted no searches (reported as pydantic/pydantic-ai#15148). The queries are the part of the record you can rely on. You show them to the owner, and you add a setting that turns the search off.

No API key and no network are needed. The real search only runs at Google, and TestModel refuses any request that carries a native tool. So a stand-in model (FunctionModel) plays Google: its answer holds the record of a search, shaped like the ones Gemini sent while the episode was made: queries, and no sources.

## Before you start

From the course folder, run the tests once. You should see 5 pass and 7 fail: the failing ones are your assignment.

```sh
cd assistant
uv run pytest tests/test_ep02c.py
```

Read search() near the top of tests/test_ep02c.py: the two parts one search leaves in a response. Then read the first five tests: they show what the video showed, that the search needs no trip back to your code.

## Part 1: say what was searched

Every query the bot sends goes to Google, and on Gemini 3 each one is billed. The owner should see them. Add a line under the reply:

```sh
No, the Lakers lost 99-96.

Searched: Lakers game November 27 2026; Lakers game last night
```

- Write searches(messages: list[ModelMessage]) -> list[str]. Go through the ModelResponse messages; for each NativeToolCallPart whose tool_name is WebSearchTool.kind ('web_search'), take part.args_as_dict().get('queries', []).
- Each query once, in the order it first appears. Calls to your own tools (ToolCallPart) are not searches.
- In poll_once, after text = result.output.text: if searches(result.new_messages()) found any, add a blank line, Searched: and the queries joined with “; ”. No search, no line.
- Predict first: why read the messages and not result.usage? Look at what the video found on usage.

## Part 2: a setting that turns the search off

Someone may not want their questions sent to Google, or may not want to pay for searches. Add a setting WEB_SEARCH, on or off, on when it is left out.

- Give Deps a field web_search: bool = True.
- WebSearch takes a function instead of a tool: WebSearch(native=web_search_tool). The function gets ctx and is called before each model request; it returns WebSearchTool() when ctx.deps.web_search is on, and None when it is off. None leaves the search out of that request. Define it above the Agent, after Deps.
- main(): read WEB_SEARCH with the other settings, before the bot starts. A value other than on or off raises ValueError there, so a typo stops the bot at start instead of quietly searching.

The tests run main() with every setting present and stop it at its first poll, so nothing reaches the network.

## Done when

**All 12 tests pass, and the earlier episodes' tests still pass.** Then ask the real bot something only the web knows.

```sh
uv run pytest
uv run --env-file .env python bot.py
```

Try “Did the Lakers win last night?” (or your own team), then add WEB_SEARCH=off to assistant/.env, restart, and ask again. The model chooses whether to search, so it may look in your email first; that is a run, not a rule.

**Searching costs money, per query.** On Gemini 3, Google bills each search query on top of the tokens; check the price on Google's Gemini API pricing page before you leave the bot running, and count the Searched: lines rather than usage. And what Google read was written by strangers: chapter 6 is about handling that.
