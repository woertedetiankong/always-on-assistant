[English](ep02c.md) · [看这一集的视频](https://buildautonomy.dev/courses/pydantic-ai/ep02c)

*第 2c 集 · 作业*

# 告诉主人它搜了什么，以及一个关掉搜索的设置

视频里的机器人只用一行 capabilities=[WebSearch()] 就能上网搜索。Google 在模型请求里做搜索，回来的是这次运行消息里的一份记录：一个装着搜索词的 NativeToolCallPart，和一个 NativeToolReturnPart。输出用的是我们的 Reply 时，Gemini 不发来源，框架的 usage 也数不到搜索次数（已报告为 pydantic/pydantic-ai#15148）。记录里靠得住的是搜索词。你要把它们给主人看，再加一个关掉搜索的设置。

不需要 API key，也不联网。真正的搜索只在 Google 那边运行，而 TestModel 会拒绝任何带原生工具的请求。所以由一个替身模型（FunctionModel）来扮演 Google：它的回答里装着一次搜索的记录，样子照着做这一集时 Gemini 发来的那样：有搜索词，没有来源。

## 开始之前

在课程目录里先跑一遍测试。你应该看到 5 个通过、7 个失败：失败的就是你的作业。

```sh
cd assistant
uv run pytest tests/test_ep02c.py
```

读一遍 tests/test_ep02c.py 开头附近的 search()：一次搜索在回答里留下的两个部分。再读前五个测试：它们验证的就是视频里讲的，搜索不需要回到你的代码跑一趟。

## 第一部分：说出搜了什么

机器人发出的每个搜索词都会发给 Google，在 Gemini 3 上每个都要收费。主人应该看得到它们。在回复下面加一行：

```sh
No, the Lakers lost 99-96.

Searched: Lakers game November 27 2026; Lakers game last night
```

- 写 searches(messages: list[ModelMessage]) -> list[str]。遍历其中的 ModelResponse；每遇到一个 tool_name 是 WebSearchTool.kind（'web_search'）的 NativeToolCallPart，就取 part.args_as_dict().get('queries', [])。
- 每个搜索词只出现一次，按第一次出现的顺序。对你自己工具的调用（ToolCallPart）不算搜索。
- 在 poll_once 里，text = result.output.text 之后：如果 searches(result.new_messages()) 找到了搜索词，就加一个空行、Searched: 和用"; "连起来的搜索词。没有搜索就不加。
- 先预测：为什么读消息，而不是读 result.usage？想想视频里 usage 那一段发现了什么。

## 第二部分：一个关掉搜索的设置

有人可能不想把问题发给 Google，或者不想为搜索付钱。加一个设置 WEB_SEARCH，取值 on 或 off，不设时为 on。

- 给 Deps 加一个字段 web_search: bool = True。
- WebSearch 可以接收一个函数而不是工具：WebSearch(native=web_search_tool)。这个函数拿到 ctx，每次请求模型之前被调用；ctx.deps.web_search 为 on 时返回 WebSearchTool()，为 off 时返回 None。返回 None，这次请求里就没有搜索。把它定义在 Deps 之后、Agent 之前。
- main()：和其他设置一起，在启动前读 WEB_SEARCH。on 和 off 以外的值在那里就抛 ValueError，这样打错字会让机器人在启动时停下，而不是悄悄地照样搜索。

测试在所有设置都齐全的情况下运行 main()，并在它第一次轮询时让它停下，所以不会联网。

## 完成的标准

**12 个测试全部通过，前几集的测试也仍然通过。** 然后问真的机器人一件只有网上才知道的事。

```sh
uv run pytest
uv run --env-file .env python bot.py
```

试试问 "Did the Lakers win last night?"（或者换成你自己支持的球队），然后在 assistant/.env 里加上 WEB_SEARCH=off，重启，再问一次。要不要搜索由模型决定，所以它有时会先去翻你的邮件；那是某一次运行的样子，不是规律。

**搜索按搜索词收费。** 在 Gemini 3 上，Google 在 token 之外按每个搜索词收费；让机器人一直跑之前，先在 Google 的 Gemini API 价格页上看一下价格，并且数 Searched: 那几行，而不是看 usage。还有，Google 读到的内容是陌生人写的：第 6 章讲怎么处理这一点。
