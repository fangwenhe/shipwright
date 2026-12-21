# shipwright

**让 AI agent 帮你发 iOS 版本，而且护栏是真的拦得住。**

![demo](assets/demo.png)

Shipwright 是一个 App Store Connect 的 MCP server。你对 Claude Code、Cursor 这类工具说一句"把 2411 这个 build 发到 2.4.1"，它就能真的去查状态、挂 build、改 What's New、提审、等构建处理完。

有意思的不是"它能写"，而是**它不写**——除非你亲口确认，而且这个"不写"是被测试覆盖的。

## 解决什么问题

发一个版本大概是在 App Store Connect 里点十几次：找版本、等处理、挂 build、发现忘了写更新说明、保存、提审、然后再刷五次看有没有进审核。每个独立开发者都干过这件事，而且每个月都会有一次手滑。

这种有状态、按顺序、极其无聊的活儿，正好是 agent 擅长的。但你不会想让一个语言模型只差一次工具调用就能把你的 App 提交审核。所以真正要设计的不是"能不能写"，而是"什么东西拦得住它"。

## 60 秒上手，不需要任何凭据

```bash
git clone https://github.com/fangwenhe/shipwright && cd shipwright
pip install -e .
shipwright demo
```

`demo` 跑在离线 fixture 后端上：不要 Apple 账号、不要密钥、不联网。你会看到一份真实的发版计划、一次真实的拒绝、一次真实的应用、一次真实的幂等重试。完整输出在 [`assets/demo.txt`](assets/demo.txt)。

## 给 CI 用的命令行输出

`plan`、`apply` 默认给人看；加 `--json` 后在 stdout 输出同一份工具结果的 JSON 文档，事件日志走 stderr。

```bash
shipwright plan --json --app 6500000001
shipwright apply --json --app 6500000001 --notes "Faster scoring." --confirm
```

退出码是契约的一部分：`0` 成功，`2` 被护栏拦下（写入未开启，或缺确认），`1` 其他失败。被拦下的计划照样打印完整 JSON 正文，包括那份没能执行的计划。

## 接进你的 agent

Claude Code：

```bash
claude mcp add shipwright -- python -m shipwright serve
```

Cursor 或其他 MCP 客户端（`mcp.json`）：

```json
{
  "mcpServers": {
    "shipwright": {
      "command": "python",
      "args": ["-m", "shipwright", "serve"],
      "env": {
        "ASC_KEY_ID": "XXXXXXXXXX",
        "ASC_ISSUER_ID": "00000000-0000-0000-0000-000000000000",
        "ASC_PRIVATE_KEY_PATH": "~/.appstoreconnect/private_keys/AuthKey_XXXXXXXXXX.p8"
      }
    }
  }
}
```

然后正常说话就行：

> 我有哪些 App？
> GlowScore 现在什么审核状态？
> 给 2.4.1 出一份发布计划，挂 2411 这个 build，更新说明写"低端机评分更快"。

agent 会调 `prepare_release`，把计划给你看，然后停下——什么都没改。你说"可以"它才继续。

v0.1.0 只支持源码安装，还没有发到 PyPI。

## 工具清单

只读，随时可调：

- `check_setup` —— 当前后端、是否允许写、调用计数
- `list_apps` —— app id、名称、bundle id
- `get_review_status` —— 当前状态 + 唯一的下一步
- `list_builds` —— 最新在前，带处理状态
- `prepare_release` —— 返回精确计划，不产生任何变更
- `wait_for_build` —— 轮询到 VALID，或者给出失败原因

写入，需要确认：

- `apply_release` —— 挂 build、改更新说明（幂等）
- `submit_for_review` —— 创建并提交审核（不可逆）

## 护栏：三道独立开关

**一、默认只读。** `SHIPWRIGHT_ALLOW_WRITE` 默认关闭，所有写工具直接返回 `policy_denied` 并附上开启方式。刚装好的服务即使被恶意 prompt 攻击也改不了你的账号。

**二、确认来自对话，不是来自模型。** 每个写工具都有 `confirm` 参数，系统提示明确要求 agent 不得自行置 true。拒绝时返回的是结构化原因，不是堆栈——模型看到 `confirmation_required` 会停下来问你，看到异常只会反复重试。

```json
{
  "ok": false,
  "code": "confirmation_required",
  "message": "Write action \"apply_release\" was blocked: it needs explicit user confirmation.",
  "hint": "Show the user what would change, then call again with confirm=true. Never set confirm=true on your own."
}
```

**三、重试有上限，写操作不盲目重试。** 读操作带指数退避和抖动重试；`submit_for_review` 遇到 429 **不重试**——重试一个非幂等的 POST 就是造出两条提交。它会直接失败，并在提示里写清楚原因。

另外两条在实战里更重要的性质：

- **apply 幂等。** 同一份发布跑两遍，第二遍返回 `changed: []`。已经处于目标状态的步骤是跳过，不是重复执行。
- **密钥进不了日志。** JWT、PEM 私钥、`*_key` 字段在写事件前就被替换成 `[REDACTED]`，用户可以直接把日志贴进 issue。

## 切到真实环境

1. App Store Connect → Users and Access → Integrations → **App Store Connect API** → Team Keys。
2. 建一个 **App Manager** 角色的 key，`.p8` 只能下载一次。
3. 导出 `ASC_KEY_ID`、`ASC_ISSUER_ID`、`ASC_PRIVATE_KEY_PATH`。
4. 跑 `shipwright doctor`，应该显示 `backend: live` 和可见的 App 数量。
5. 先别开写入，看几份计划确认它理解对了，再设 `SHIPWRIGHT_ALLOW_WRITE=1`。

## 评测

24 条行为用例，跑的是真实核心逻辑，后端按"最烦人的方式"失败：429、断网、密钥过期、构建卡在处理中、分页返回重复 id。

```bash
PYTHONPATH=src python3 evals/run.py
```

六组：护栏 9 条、幂等 2 条、容错 6 条、正确性 3 条、安全 1 条、CLI 3 条。结果写到 `evals/report.json`，CI 可以比对两次提交的行为差异。加一条用例只需要往 `evals/cases.json` 里加一个 JSON 对象。

## 为什么不是 fastlane

fastlane 成熟、庞大、能跑整条 CI。你需要那个就用那个。

这是另一种形状：一个小小的 MCP server，能对话、先给计划再动手、没有人类确认就不写。它服务的是"我已经在 agent 会话里，这件事应该一句话解决"的时刻，而不是"我要新建一个 lane 文件"。

## 路线图

- 从本地目录同步截图和预览图（提审的另一半）
- TestFlight 分组管理
- Google Play 用同一套工具名对齐
- 面向 App 工作室的多应用发版列车
- 驳回分诊：读出被引用的条款，给出修改建议

## 参与

看 [CONTRIBUTING.md](CONTRIBUTING.md)。一句话版本：改护栏必须配一条 eval，`python3 evals/run.py` 必须全绿。

MIT 协议。变更记录看 [CHANGELOG.md](CHANGELOG.md)；护栏漏洞怎么报、以及本工具明确不防什么，看 [SECURITY.md](SECURITY.md)。
