[中文](ep03b.zh.md) · [Watch the episode](https://buildautonomy.dev/courses/pydantic-ai/ep03b)

*EPISODE 3b · ASSIGNMENT*

# The 51st request, and a /new that really erases

The bot from the video keeps every conversation in one SQLite file: SqliteConversationStore writes the five methods ConversationStore asks for, poll_once loads the chat’s conversation, hands it to agent.run(conversation=...) and saves the result. A restart forgets nothing. That leaves two things for you: keep a long conversation usable, and make /new really erase what was said.

No Telegram token and no API key are needed. fake_telegram.py stands in for Telegram’s servers, a stand-in model (FunctionModel) replaces Gemini, and every test gets its own database file in a temporary folder.

## Before you start

From the course folder, run the tests once. You should see 12 pass and 5 fail: the failing ones are your assignment.

```sh
cd assistant
uv run pytest tests/test_ep03b.py
```

First read the first ten tests: they check what the video showed. A restart remembers the conversation, each message is stored once, the entries form a chain through parent_id, a failed run saves nothing, each chat has its own record, and a save made from a stale copy is refused with ConversationConflict. Two tests in part 2 pass already too: they are there so a solution does not delete too much.

You can open the file the bot writes with Python’s own sqlite3 and look at the two tables:

```sh
uv run python -c "import sqlite3; db = sqlite3.connect('assistant.db'); print(db.execute('SELECT id, parent_id FROM entries').fetchall())"
```

## Part 1: the 51st request

A run caps its model requests: by default UsageLimits(request_limit=50) (pydantic_ai/usage.py:559). That stops a model that calls tools forever. But a run started with conversation= starts counting from the conversation’s usage, copied from the record (_agent_graph.py:432). In 3a, message_history= carried no usage, so each message got its own 50. Now the whole chat shares them: once it has used 50 requests in total, every next message fails with UsageLimitExceeded, whatever it says. Found while this episode was being made; the first test sends 51 short messages and shows it.

- In poll_once, hand agent.run a usage_limits= that gives this message 50 requests of its own, counted on top of what the conversation has already used (conversation.usage.requests).
- The limit must still work: a model that calls a tool on every request is stopped after 50 requests of this message, and the owner gets the usual Sorry line.
- Predict first: in the second test, the conversation has used 1 request before the looping message. At what total does your limit stop it?

## Part 2: /new really erases

/new calls store.delete, which calls delete_record. The video’s delete_record removes the record and keeps the entries: the base class allows that, as long as the store says so. So after “My door code is 4821.” and /new, the conversation is gone, but the door code is still in the file. Make delete_record take the entries with it.

- In the same transaction as the record, delete every entry that no remaining record reaches. A record reaches its head_id and the entries in its branches, and from each of those, every entry up the parent_id chain.
- Why not simply delete the chat’s own chain? Because store.fork makes a new record that points into the same entries: deleting the original must leave the fork whole (test_a_fork_keeps_the_history_it_shares). And a branch the conversation left (store.branch) is part of it, so it goes too.
- Change the class docstring too: it says what delete_record keeps.

## Done when

**All 17 tests pass, and the earlier episodes' tests still pass.** Then talk to the real bot, stop it, and start it again.

```sh
uv run pytest
uv run --env-file .env python bot.py
```

Try “Remind me to call the dentist tomorrow at 3pm.”, stop the bot with Ctrl-C, start it, and send “Make it 4pm instead.”. The conversation lives in assistant.db in the assistant folder; set ASSISTANT_DB to put it somewhere else. In the container it is /data/assistant.db, on the volume compose.yaml calls conversations: docker compose down keeps it, docker compose down --volumes erases it.

**Every request still sends the whole conversation.** Storing it changes nothing about its length: the input tokens grow with every message until /new. Episode 8c summarizes the old part. The bot still has no reminders that fire: that is episode 4c.

Since 3b two tests of episode 3a have changed, both about the dict 3b replaces: test_the_conversations_are_kept_in_the_dict_handed_in is now test_the_conversations_are_kept_in_the_store_handed_in (the same checks, read from the store), and test_main_starts_with_no_conversations now checks that main hands poll_once a store with no records. At the ep03a-start tag they are as they were.
