[English](ep03a.md) · [看这一集的视频](https://buildautonomy.dev/courses/pydantic-ai/ep03a)

*第 3a 集 · 作业*

# /new 开始一段新对话，每条消息都带上发送时间

视频里的机器人为每个聊天保存一个消息列表：每次运行把列表交进去（message_history=），再把运行给回来的更长的列表存起来（result.all_messages()）。模型自己什么都不记得，它看到的就是这个列表。于是有两件事要你来做：让主人能把列表清掉，重新开始；让列表里的每条消息带上它是什么时候发的。

不需要 Telegram token，也不需要 API key。fake_telegram.py 扮演 Telegram 的服务器，一个替身模型（FunctionModel）代替 Gemini，并且记下它收到的每个请求，所以测试能读到模型本来会看到的东西。

## 开始之前

在课程目录里先跑一遍测试。你应该看到 9 个通过、7 个失败：失败的就是你的作业。

```sh
cd assistant
uv run pytest tests/test_ep03a.py
```

先读 tests/test_ep03a.py 里 Script 的三个小方法：prompts()、replies()、tool_results()。它们从一个请求里取出你发过的消息、机器人以前的回复、工具的结果。再读前七个测试：它们验证的就是视频里讲的，第二条消息的请求里带着第一轮对话，每个聊天各有各的列表，失败的运行不往列表里加东西。

## 第一部分：/new 开始一段新对话

列表只会越来越长，每次请求都把它整个发出去。做视频时录的一次五条消息的对话里，每次请求的输入 token 从 556 涨到了 2,654。而且旧话题会干扰新话题。给主人一个命令：发 /new，这个聊天的列表就清空。

- 在 poll_once 里，检查完是不是主人之后、运行 agent 之前：如果消息去掉首尾空白后正好是 /new，就把这个聊天从 histories 里拿掉，回复一句话（比如 Started a new conversation.），然后处理下一条。
- /new 是发给机器人自己的命令，不发给模型：不花一次模型请求。
- 只清发来 /new 的那个聊天。陌生人发的 /new 什么都不做，也不回复。
- “What does /new do?” 是一条普通消息，照常交给模型。
- 先预测：/new 之后发的第一条消息，请求里有几条消息？

## 第二部分：每条消息都带上发送时间

机器人把“现在几点”写在 instructions 里（now()）。但每次请求只带最新的那份 instructions：以前的消息到了模型那里，没有时间。所以昨天说的“明天下午三点”，今天再接一句“改成四点”，模型不知道那个“明天”是哪天说的。做这一集时，在真的 Gemini 上录了四次：第一条消息在昨天发，“Make it 4pm instead.”在今天发。视频结尾的机器人有两次把提醒改到了错的那一天；交了这份作业的机器人四次都对。

```sh
[Thursday 2026-12-03 15:00] Remind me to call the dentist tomorrow at 3pm.
[Friday 2026-12-04 09:30] Make it 4pm instead.
```

- Telegram 的每条消息都带着发送时间：date，从 1970 年起的秒数。给 Message 加一个字段 date: datetime，Pydantic 会把这个数读成一个 UTC 时间。
- 写 stamped(message, tz) -> str：在消息文字前面加上方括号里的发送时间，换算到主人的时区，格式和 now() 用的一样（%A %Y-%m-%d %H:%M），后面一个空格。
- 在 poll_once 里把 stamped(message, deps.tz) 交给 agent.run，而不是 message.text。这样时间就留在列表里，以后每次请求都带着它。判断 /new 时仍然看原来的 message.text。
- 在 Agent 的 instructions 里加一句话，告诉模型每条消息开头方括号里的是发送时间。没有这句话，录的四次里有两次模型把回复写成了“Call the dentist”。

## 完成的标准

**16 个测试全部通过，前几集的测试也仍然通过。** 然后和真的机器人聊几句。

```sh
uv run pytest
uv run --env-file .env python bot.py
```

试试 “Remind me to call the dentist tomorrow at 3pm.”，再发 “Make it 4pm instead.”，然后 /new，再发一次 “Make it 4pm instead.”。最后那一次模型又不知道“它”指什么了：它可能会花一两分钟去翻日历、邮件和网页。那是某一次运行的样子，不是规律。

**列表只在内存里。** 把机器人停掉再启动，所有对话都没了。第 3b 集把它们存进 SQLite。另外机器人现在还没有真的提醒：它回答说设好了，但要到第 4c 集才会有东西按时触发。

自 3a 起，第 1b 集的一个测试改了：原来的 test_every_message_starts_a_fresh_run 断言第二次运行拿不到第一次的消息，这正是这一集改掉的行为。main 上它现在叫 test_the_second_run_is_handed_the_first_ones_messages；ep01b-start 这个 tag 上还是原来的样子。

自 3b 起，这一集的两个测试改了，都和 3b 用 SQLite 存储换掉的那个字典有关：test_the_conversations_are_kept_in_the_dict_handed_in 现在叫 test_the_conversations_are_kept_in_the_store_handed_in，test_main_starts_with_no_conversations 现在检查 main 交给 poll_once 的是一个没有记录的存储。ep03a-start 这个 tag 上还是这一页写的样子。
