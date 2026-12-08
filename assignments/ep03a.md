[中文](ep03a.zh.md) · [Watch the episode](https://buildautonomy.dev/courses/pydantic-ai/ep03a)

*EPISODE 3a · ASSIGNMENT*

# /new starts a fresh conversation, and every message says when it was sent

The bot from the video keeps one list of messages per chat: every run is handed the list (message_history=), and the longer list the run gives back is stored (result.all_messages()). The model itself remembers nothing; that list is all it sees. That leaves two things for you: let the owner clear the list and start again, and make every message in the list say when it was sent.

No Telegram token and no API key are needed. fake_telegram.py stands in for Telegram’s servers, and a stand-in model (FunctionModel) replaces Gemini and keeps every request it was sent, so a test can read what the model would have seen.

## Before you start

From the course folder, run the tests once. You should see 9 pass and 7 fail: the failing ones are your assignment.

```sh
cd assistant
uv run pytest tests/test_ep03a.py
```

First read the three small methods of Script in tests/test_ep03a.py: prompts(), replies() and tool_results(). They take your messages, the bot’s earlier replies and the tool results out of one request. Then read the first seven tests: they check what the video showed, that the second message’s request carries the first exchange, that each chat has its own list, and that a failed run adds nothing to it.

## Part 1: /new starts a fresh conversation

The list only grows, and every request sends all of it. In a five-message conversation recorded for the video, the input tokens per request went from 556 to 2,654. And an old topic gets in the way of a new one. Give the owner a command: send /new and this chat’s list is emptied.

- In poll_once, after the owner check and before the agent runs: if the message, with spaces at both ends removed, is exactly /new, take this chat out of histories, send one line back (such as Started a new conversation.), and go on to the next update.
- /new is a command for the bot itself, not for the model: it costs no model request.
- Only the chat that sent /new is cleared. A stranger’s /new does nothing and gets no answer.
- “What does /new do?” is an ordinary message and goes to the model as usual.
- Predict first: how many messages does the request hold for the first message sent after /new?

## Part 2: every message says when it was sent

The bot writes the current time into the instructions (now()). But a request carries only the newest instructions: an earlier message reaches the model with no time on it. So when “tomorrow at 3pm” was said yesterday and “make it 4pm” follows today, the model cannot tell which day that “tomorrow” was said on. While this episode was made, this was recorded four times on real Gemini: the first message sent yesterday, “Make it 4pm instead.” sent today. The bot from the video’s end moved the reminder to the wrong day in two of them; the bot with this assignment done got all four right.

```sh
[Thursday 2026-12-03 15:00] Remind me to call the dentist tomorrow at 3pm.
[Friday 2026-12-04 09:30] Make it 4pm instead.
```

- Every Telegram message carries the time it was sent: date, in seconds since 1970. Give Message a field date: datetime; Pydantic reads the number as a UTC time.
- Write stamped(message, tz) -> str: the message’s text with the time it was sent in front, in square brackets, in the owner’s time zone and in the format now() uses (%A %Y-%m-%d %H:%M), then one space.
- In poll_once hand agent.run stamped(message, deps.tz) instead of message.text. The time then stays in the list and goes out with every later request. The /new check still looks at the plain message.text.
- Add one sentence to the Agent’s instructions saying that each message starts with the time it was sent, in square brackets. Without it, in two of four recorded takes the model wrote its reply as “Call the dentist”.

## Done when

**All 16 tests pass, and the earlier episodes' tests still pass.** Then talk to the real bot for a few messages.

```sh
uv run pytest
uv run --env-file .env python bot.py
```

Try “Remind me to call the dentist tomorrow at 3pm.”, then “Make it 4pm instead.”, then /new, then “Make it 4pm instead.” once more. That last time the model again cannot know what “it” is: it may spend a minute or two going through the calendar, the email and the web. That is a run, not a rule.

**The list lives in memory.** Stop the bot and start it again, and every conversation is gone. Episode 3b keeps them in SQLite. The bot also has no reminders yet: it answers that it set one, and nothing fires until episode 4c.

Since 3a one test of episode 1b has changed: test_every_message_starts_a_fresh_run used to say that the second run is not handed the first one’s messages, which is the behaviour this episode ends. On main it is now test_the_second_run_is_handed_the_first_ones_messages; at the ep01b-start tag it is as it was.

Since 3b two tests of this episode have changed, both about the dict 3b replaces with a SQLite store: test_the_conversations_are_kept_in_the_dict_handed_in is now test_the_conversations_are_kept_in_the_store_handed_in, and test_main_starts_with_no_conversations now checks that main hands poll_once a store with no records. At the ep03a-start tag they are as this page describes.
