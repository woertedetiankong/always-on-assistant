[English](ep03b.md) · [看这一集的视频](https://buildautonomy.dev/courses/pydantic-ai/ep03b)

*第 3b 集 · 作业*

# 第 51 次请求，以及真正删掉东西的 /new

视频里的机器人把每段对话存进一个 SQLite 文件：SqliteConversationStore 写好了 ConversationStore 要求的五个方法，poll_once 读出这个聊天的对话，交给 agent.run(conversation=...)，再把结果存回去。重启之后什么都不会忘。于是有两件事要你来做：让一段很长的对话也一直能用；让 /new 真的把说过的话删掉。

不需要 Telegram token，也不需要 API key。fake_telegram.py 扮演 Telegram 的服务器，一个替身模型（FunctionModel）代替 Gemini，每个测试都在临时文件夹里用自己的数据库文件。

## 开始之前

在课程目录里先跑一遍测试。你应该看到 12 个通过、5 个失败：失败的就是你的作业。

```sh
cd assistant
uv run pytest tests/test_ep03b.py
```

先读前十个测试：它们验证的就是视频里讲的。重启后对话还在，每条消息只存一次，条目通过 parent_id 连成一条链，失败的运行什么都不存，每个聊天有自己的一条记录，从过期副本发起的保存会被 ConversationConflict 拒绝。第二部分里有两个测试现在就能通过：它们防止你的写法删得太多。

机器人写的文件可以用 Python 自带的 sqlite3 打开，看看那两张表：

```sh
uv run python -c "import sqlite3; db = sqlite3.connect('assistant.db'); print(db.execute('SELECT id, parent_id FROM entries').fetchall())"
```

## 第一部分：第 51 次请求

每次运行都限制模型请求的次数：默认是 UsageLimits(request_limit=50)（pydantic_ai/usage.py:559）。这能拦住一个没完没了调工具的模型。但用 conversation= 启动的运行，会从对话的累计用量开始数，这个用量是从记录里复制来的（_agent_graph.py:432）。3a 的 message_history= 不带用量，所以每条消息各有 50 次。现在整个聊天共用这 50 次：一旦累计用满，之后每条消息都会以 UsageLimitExceeded 失败，不管它说的是什么。这是做这一集时发现的；第一个测试发 51 条短消息，就能看到。

- 在 poll_once 里给 agent.run 传一个 usage_limits=，让这条消息自己有 50 次请求，在对话已经用掉的次数（conversation.usage.requests）之上再加。
- 限制本身还得起作用：一个每次都调工具的模型，在这条消息用了 50 次请求后被拦下，主人收到平常那句 Sorry。
- 先预测：第二个测试里，在那条停不下来的消息之前，对话已经用了 1 次请求。你的限制会在累计到多少时拦下它？

## 第二部分：/new 真的删掉

/new 调用 store.delete，它再调用 delete_record。视频里的 delete_record 删掉记录、保留条目：基类允许这样做，只要存储自己写明。所以发了“My door code is 4821.”再发 /new，对话没了，门锁密码却还在文件里。让 delete_record 把条目一起删掉。

- 在删记录的同一个事务里，删掉所有剩下的记录都够不到的条目。一条记录能够到它的 head_id 和 branches 里的条目，再从每一个出发，沿着 parent_id 往上的所有条目。
- 为什么不直接删掉这个聊天自己的那条链？因为 store.fork 会建一条新记录，指向同一批条目：删掉原来那段对话，分叉出去的那段必须完好（test_a_fork_keeps_the_history_it_shares）。而对话自己留下的分支（store.branch）也属于它，所以要一起删。
- 类的 docstring 也要改：它写着 delete_record 保留什么。

## 完成的标准

**17 个测试全部通过，前几集的测试也仍然通过。** 然后和真的机器人聊几句，停掉它，再启动。

```sh
uv run pytest
uv run --env-file .env python bot.py
```

试试 “Remind me to call the dentist tomorrow at 3pm.”，用 Ctrl-C 停掉机器人，再启动，然后发 “Make it 4pm instead.”。对话存在 assistant 文件夹里的 assistant.db；设置 ASSISTANT_DB 可以换个位置。在容器里是 /data/assistant.db，放在 compose.yaml 叫 conversations 的那个卷上：docker compose down 会保留它，docker compose down --volumes 会删掉它。

**每次请求仍然把整段对话发出去。** 存起来并不会让它变短：输入 token 随每条消息增长，直到 /new。第 8c 集会把旧的部分写成摘要。机器人也还没有会按时触发的提醒：那是第 4c 集。

自 3b 起，第 3a 集的两个测试改了，都和 3b 换掉的那个字典有关：test_the_conversations_are_kept_in_the_dict_handed_in 现在叫 test_the_conversations_are_kept_in_the_store_handed_in（检查的内容一样，改从存储里读），test_main_starts_with_no_conversations 现在检查 main 交给 poll_once 的是一个没有记录的存储。ep03a-start 这个 tag 上还是原来的样子。
