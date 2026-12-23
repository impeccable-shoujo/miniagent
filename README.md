# MiniAgent

从零实现的最小可用 Agent：不依赖任何 Agent 框架，核心 Runtime（主循环、输出解析、工具调度、会话、上下文压缩、长期记忆、流式渲染）全部自研。仅用 Python 3.10+ 与 `httpx` 一个运行时依赖，离线可演示、离线可测试。

---

## 1. 能力一览

① **自研 Agent 主循环**：接收输入 → 判断直接回答还是调用工具 → 执行工具 → 根据结果继续 loop 或返回答案；单轮最多 `max_steps` 步（默认 8），到上限强制收尾。  
② **5 个内置工具 + 注册机制**：`calculator`（AST 白名单安全求值，不用 `eval`）、`search`（离线语料检索）、`weather`（离线 mock）、`todo`（按 session 隔离）、`read_docs`（读取知识库文档并防路径穿越）；每个工具都有名称、描述、JSON Schema，系统提示中的工具清单自动生成。  
③ **输出协议与容错解析**：默认使用自研 `<thought>` / `<tool_call>` / `<final>` 文本协议；兼容代码块围栏、大小写标签、全角括号、`args` 别名、无标签 JSON 降级；解析失败把错误回灌给模型重写（最多 2 次）。同时支持 OpenAI 原生 `tool_calls`（`LLM_MODE=native` / `auto`）。  
④ **多 Session 隔离**：每个窗口一个独立 session，历史、摘要、待办、trace 各自持久化；`/new`、`/sessions`、`/switch`、`/history`、`/rename` 随时切换续聊。  
⑤ **分层 Context 管理**：系统提示 → 长期记忆 → 会话摘要 → 最近消息原文；超过预算按用户 Turn 边界压缩为摘要（LLM 摘要失败自动降级抽取式摘要），仍超预算则硬截断兜底。  
⑥ **长期记忆**：每轮结束后独立调用抽取用户长期事实，去重持久化；下一轮开头按词项相关度召回 Top-K。召回时机与放置方式见 [第 5 节](#5-memory-召回时机与放置方式必答项)。  
⑦ **SSE 流式输出**：逐行解析 SSE、实时渲染思考过程与最终答案、跨 chunk 聚合 `tool_calls`，记录首 token 延迟；`--no-stream` 可降级。  
⑧ **异常处理与可观测性**：LLM 可重试错误指数退避 3 次、工具错误统一转成 `{ok:false,error,hint}` 回灌、会话损坏跳过告警；每个 session 一份 JSONL trace，`/trace` 可回放。  
⑨ **离线 Mock 与测试**：`--llm mock` 无 Key 可完整演示；`pytest` 离线 **133 passed, 3 skipped**（3 条真实模型用例默认跳过）；配置真实 Key 后 `pytest -m live` **3 passed**。

---

## 2. 快速开始

### 2.1 环境要求

① Python 3.10+（开发与测试环境为 3.12.13）  
② 运行时依赖仅 `httpx>=0.27`；开发/测试依赖 `pytest>=8`  
③ 无需任何 Agent 框架（无 langgraph / openhands / openclaw / PI 等）

### 2.2 安装

```bash
cd miniagent
pip install -e ".[dev]"     # 等价于 pip install httpx pytest 并在仓库根目录运行
```

> `knowledge/` 语料随包打包在 `miniagent/knowledge/`，`pip install .` 或 `pip install -e ".[dev]"` 后均可从任意目录运行；不安装也可以直接 `pip install httpx pytest` 后 `python -m miniagent ...`。

### 2.3 配置模型（可选，不配也能用 mock 模式）

```bash
cp .env.example .env
```

编辑 `.env`：

```dotenv
LLM_API_KEY=sk-your-key-here
LLM_BASE_URL=https://api.openai.com/v1   # 任意 OpenAI 兼容端点：DeepSeek / 智谱 / 通义 / OpenAI 等
LLM_MODEL=gpt-4o-mini
LLM_MODE=auto          # auto | text | native
STREAM=true            # 是否使用 SSE 流式输出
```

> **密钥安全**：代码中不出现任何真实 API Key；`.env` 已在 `.gitignore` 中；`doctor` 只打印掩码后的 Key（如 `sk-****abcd`）。也可以不写 `.env`，直接通过环境变量注入。

### 2.4 运行

```bash
# 检查配置、依赖、数据目录、已注册工具、离线语料
python -m miniagent doctor

# 交互式 REPL（多窗口会话）
python -m miniagent chat

# 单轮执行
python -m miniagent run "算一下 (128 * 37 + 512) / 16"

# 无 API Key 的离线演示（规则桩，不访问网络）
python -m miniagent chat --llm mock
python -m miniagent run "帮我查一下广州天气，然后记个待办：明天带伞" --llm mock

# 关闭流式
python -m miniagent chat --no-stream
```

安装后也可直接使用 `miniagent` 命令（等价于 `python -m miniagent`）。

### 2.5 多窗口演示（mock 模式即可跑通）

```text
你 › /new 窗口1
你 › 帮我查一下广州天气，然后记个待办：明天带伞
     → 调用 weather(广州)、todo(add 明天带伞)，汇总回答
你 › 刚才的待办是什么？
     → 不调用工具，直接基于上一轮历史回答
你 › /new 窗口2
你 › 帮我写一份本周周报，并记个待办：周五前发周报
你 › /sessions          # 看到两个独立会话
你 › /switch <窗口1 id>  # 切回窗口 1 继续聊
你 › /history 5         # 查看最近消息
你 › /memory            # 查看长期记忆与当前会话摘要
你 › /trace 5           # 查看最近 trace 事件
你 › /exit
```

### 2.6 测试

```bash
pytest                       # 离线全量：133 passed, 3 skipped
pytest -m live               # 真实模型冒烟（需先设置 LLM_API_KEY）
pytest --cov=miniagent       # 可选覆盖率（需 pip install pytest-cov）
```

---

## 3. 系统设计

### 3.1 总体架构

```text
┌──────────────────────────── CLI (cli.py / __main__.py) ────────────────────────────┐
│  chat REPL  │  run 单轮  │  doctor 自检  │  斜杠命令  │  StreamPrinter 流式渲染      │
└───────────────────────────────────┬────────────────────────────────────────────────┘
                                    │ run_turn(session, input, on_delta)
┌───────────────────────────────────▼────────────────────────────────────────────────┐
│                          AgentLoop (loop.py)  核心状态机                            │
│  记忆召回 → 上下文压缩 → ┌─ 组装上下文 → LLM → 解析 → 工具执行 ─┐ → final / 收尾      │
│                          └──────────── 最多 max_steps 步 ──────┘                   │
└───────┬──────────────┬───────────────┬───────────────┬───────────────┬─────────────┘
        │              │               │               │               │
   ┌────▼────┐   ┌─────▼─────┐   ┌─────▼─────┐   ┌─────▼─────┐   ┌─────▼─────┐
   │ context │   │  parser   │   │  tools    │   │  session  │   │  memory   │
   │ 组装/压缩│   │ 协议解析   │   │ 注册/执行  │   │ JSON 持久化│   │ 抽取/召回  │
   └─────────┘   └───────────┘   └─────┬─────┘   └───────────┘   └───────────┘
                                       │
                    calculator / search / weather / todo / read_docs
        ┌──────────────────────────────┴──────────────────────────────┐
        │  llm.py: OpenAICompatClient (httpx + SSE) / ScriptedLLM / RuleLLM │
        └──────────────────────────────┬──────────────────────────────┘
                                       │
                         trace.py: 每 session 一份 JSONL 事件日志
```

### 3.2 模块职责

| 模块                      | 职责                                                                             |
| ----------------------- | ------------------------------------------------------------------------------ |
| `miniagent/loop.py`     | `AgentLoop.run_turn`：Turn 状态机、解析修复、LLM 重试、步数控制与强制收尾、工具调度、记忆抽取                  |
| `miniagent/parser.py`   | 解析 `<thought>` / `<tool_call>` / `<final>` 与原生 `tool_calls`，统一输出 `LLMResponse` |
| `miniagent/tools/`      | `ToolRegistry`、`ToolSpec`、`ToolContext`、`@tool` 扩展点与 5 个内置工具                   |
| `miniagent/context.py`  | token 估算、四层上下文组装、按 Turn 边界压缩、抽取式降级、硬截断、手动 `/compact`                           |
| `miniagent/memory.py`   | `MemoryStore`：记忆模型、去重、词项打分召回、LLM 抽取、原子写                                        |
| `miniagent/session.py`  | `Session` / `Message` 模型、`SessionStore` 原子写、损坏文件跳过告警                           |
| `miniagent/llm.py`      | `OpenAICompatClient`（httpx SSE 流式 + 重试错误分类）、`ScriptedLLM`（测试）、`RuleLLM`（离线演示）  |
| `miniagent/cli.py`      | `Console`、`StreamPrinter` 标签状态机、REPL、斜杠命令、`chat`/`run`/`doctor`                |
| `miniagent/schema.py`   | 轻量 JSON Schema 校验（type / required / enum / 数值范围 / 长度 / items）                  |
| `miniagent/trace.py`    | JSONL trace 读写与上下文（turn_id / step）                                             |
| `miniagent/config.py`   | 环境变量与 `.env` 配置、Key 掩码                                                         |
| `miniagent/errors.py`   | 异常层级（`LLMError.retryable`、`ToolError`、`SessionNotFoundError` 等）                |
| `miniagent/textutil.py` | 保守 token 估算、中文二元组分词（search 与 memory 共用）                                        |

### 3.3 主循环（Turn 状态机）

单次用户输入对应一个 Turn，`run_turn` 的执行顺序：

① **准备**：生成 `turn_id`，追加用户消息并落盘；首轮自动用输入前 20 字作为会话标题。  
② **召回长期记忆**：以本轮用户输入为 query 召回 Top-K（仅 Turn 开头一次，整个 Turn 复用）。  
③ **按需压缩上下文**：估算 token 超过预算 80% 时压缩（详见 3.6）。  
④ **进入工具循环**（最多 `max_steps` 步）：  
① 组装消息：`system`（角色 + 日期 + 工具清单 + 输出协议 + 约束 + 相关长期记忆 + 会话摘要）+ 未压缩的历史消息。  
② 调用 LLM（流式时 token 到达即渲染；可重试错误指数退避 3 次）。  
③ 解析输出：原生 `tool_calls` 优先（native/auto）→ 否则解析文本协议。  
④ `parse_error`：记录 trace，把错误以 `[format_error]` 回灌给模型重写，最多 2 次，**不占 step 预算**；修复消息只参与当轮请求，不写入持久历史；总 LLM 调用上限 `max_steps + 3`（含解析修复与强制收尾）。  
⑤ `tool_calls`：把 assistant 原始输出写入历史 → 逐个校验 Schema 并执行 → 工具结果以 `tool` 消息写回历史 → 下一步。一次返回多个工具调用时顺序执行。  
⑥ `final`：写入 assistant 消息，触发记忆抽取，记录 `turn_end`，返回 `TurnResult`。  
⑤ **步数耗尽**：追加 `[system_note]` 要求模型不再调工具、直接给 `<final>`；仍无有效 final 则使用兜底文案，标记 `truncated=True`。  
⑥ **LLM 不可用**：返回 `stopped_reason="llm_error"`，并把本轮新增的 user / 工具消息、轮数与标题回滚到本轮开始前，避免把失败回合污染进历史；已有会话内容保留。

### 3.4 输出协议与解析

系统提示要求模型每次只输出以下两种形式之一：

```text
<thought>简短思考过程</thought>
<tool_call>{"name": "calculator", "arguments": {"expression": "2+2"}}</tool_call>
```

```text
<thought>简短思考过程</thought>
<final>给用户的最终回答</final>
```

解析器 `parse_llm_output` 的处理优先级：**合法工具调用 > final > parse_error > 无标签降级**。容错点包括：

① 标签大小写不敏感、允许空白与代码块围栏包裹；  
② 工具参数支持全角括号、`args` 别名、裸 JSON 工具调用；  
③ 多个 `<tool_call>` 块一次提取；  
④ 完全没有协议标签时，把整段纯文本当作 `final`（`used_fallback=True`，记 `parse_fallback` trace）；  
⑤ 工具块内 JSON 非法或缺少 `name` 时返回 `parse_error`，进入修复闭环，而不是抛异常崩溃；  
⑥ `LLM_MODE=native` 或 `auto` 且响应带原生 `tool_calls` 时，`parse_native` 转成统一的 `ToolCall` 结构，主循环无感知。

> 为什么自研文本协议而不只依赖原生 function calling：题目要求「解析 LLM 输出，提取思考过程、工具调用或最终答案」，文本协议能完整展示解析与容错能力；同时保留 native 模式兼容真实模型的原生工具调用，两种模式共用同一套主循环。

### 3.5 工具系统

`ToolRegistry` 保存每个工具的 `name` / `description` / `parameters`（JSON Schema） / `handler`。系统提示中的工具清单由注册表自动生成；新增工具只需实现一个函数并注册（或使用 `@tool` 装饰器），主循环无需改动。

| 工具           | 参数                                                   | 说明                                                                                                                 |
| ------------ | ---------------------------------------------------- | ------------------------------------------------------------------------------------------------------------------ |
| `calculator` | `expression`（必填，1–200 字符）                            | AST 白名单求值：支持 `+ - * / // % **`、括号、`sqrt/abs/round/min/max/pow/floor/ceil`；禁止属性访问、下标、变量、lambda；指数上限防 DoS；不使用 `eval` |
| `search`     | `query`（必填）、`top_k`（1–10）                            | 读取 `knowledge/search_corpus.json`，按词项重合度打分返回相关条目（离线 mock）                                                          |
| `weather`    | `city`（必填）                                           | 10 个城市的离线 mock 天气，自动兼容「广州市」等后缀                                                                                     |
| `todo`       | `action`（`add/list/done/remove`）、`content`、`todo_id` | 待办状态保存在当前 session 的 `todo_state` 中，**按 session 隔离**                                                                |
| `read_docs`  | `doc_name`（可选）                                       | 不传时列出 `knowledge/docs/` 下文档；传参时读取内容（上限 4000 字符），拒绝 `/ \ ..` 等路径穿越                                                  |

工具执行的统一契约：

① 执行前做 JSON Schema 校验（类型、必填、枚举、范围、长度、数组元素）；  
② 未知工具、参数校验失败、工具主动抛出的 `ToolError`、工具内部未捕获异常，全部转成 `{ok:false, error, hint}` 文本；  
③ 失败结果同样作为 `tool` 消息回灌给模型，由模型自行修正参数或向用户解释，主循环不会因工具失败而中断；  
④ trace 记录 `tool_call` 与 `tool_result` / `tool_error`（含耗时与结果预览）。

### 3.6 上下文管理与压缩

上下文由四层组成，按以下顺序放入请求：

```text
[L1] system：角色与日期 + 工具清单 + 输出协议 + 行为约束
[L2] system 末尾：## 相关长期记忆（Top-K，可为空）
[L3] system 末尾：## 本会话摘要（早期对话压缩结果，可为空）
[L4] messages：session.messages[summarized_until:] 的最近消息原文
```

**进 context 的内容取舍**：

① 用户输入与最终回答：作为正常 `user` / `assistant` 消息进入历史；  
② 工具调用与结果：assistant 的原始输出（含 `<tool_call>`）与 `tool` 消息进入历史，供后续轮次引用；  
③ **思考过程（`<thought>`）**：只随 assistant 原始输出保存在历史/trace 中供模型参考，不单独抽成消息，也不作为长期记忆；真正跨轮沉淀的稳定事实走长期记忆抽取；  
④ 解析修复消息（`[format_error]`）只放在本轮临时消息列表里随请求发送，不写入 `session.messages`；强制收尾指令（`[system_note]`）只用于当轮纠偏，不是真实用户意图，压缩切分时不会被当成 Turn 边界。

**压缩策略**（`maybe_compress`）：

① 触发条件：`系统提示基础部分 + 摘要 + 活跃历史` 的估算 token 超过 `context_budget * 0.8`（默认预算 6000）；  
② 切分点：只落在真实用户消息（Turn 边界）上，且切分后至少保留最近 4 条消息，保证工具调用与工具结果配对不被切开；  
③ 目标：把切走的旧 Turn 压到使剩余 token `<= budget * 0.5`；  
④ 摘要：旧摘要 + 被切走消息的转录交给 LLM，生成 300 字以内摘要（保留目标、事实、结论、待办、关键数值）；LLM 失败或返回空则降级为**抽取式摘要**（每条取首行前 120 字拼接）；  
⑤ 硬截断兜底：压缩后仍超预算时，依次执行——单 Turn 内先把更早的「assistant 工具调用 + tool 结果」组折叠成占位（保留最近一组）；再把超过预算一半的单条消息按目标 token 一次性截断；仍超则从最旧 Turn 丢弃并推进 `summarized_until`；  
⑥ 手动 `/compact`：保留最近 4 条，其余旧 Turn 立即压缩。

**轮次限制**：`max_steps` 限制单轮工具调用步数；解析修复最多 2 次且不占步数；总 LLM 调用次数上限 `max_steps + 3`（含强制收尾那次）。这些限制共同防止死循环与成本失控。

### 3.7 Session 管理

① 每个 session 一个 JSON 文件：`data/sessions/<user>/<session_id>.json`，包含 `session_id`、`title`、`messages`、`summary`、`summarized_until`、`todo_state`、`turn_count`、`created_at`、`updated_at`；  
② 写入采用临时文件 + `os.replace` 原子替换，避免进程中断写坏文件；  
③ `list()` 按 `updated_at` 降序；加载时校验 `role` 枚举与 `content` 等字段类型（`content` 为 `null` 归一为空串，其他非字符串类型视为损坏），损坏的会话文件跳过并记录告警，不影响其他会话加载；  
④ 所有存储路径都按 `user` 与 `session_id` 隔离，`session_id` 做合法性校验防路径穿越；  
⑤ 待办状态存放在 `session.todo_state`，因此窗口 1 与窗口 2 的待办互不影响；长期记忆按 `user` 共享（同一用户的窗口能记住相同偏好，见第 5 节）。


### 3.8 LLM 客户端与流式输出

`OpenAICompatClient`（`llm.py`）：

① 使用 `httpx.Client.stream("POST", ...)` 发起 OpenAI 兼容的 `/chat/completions` 请求；
② `stream=true` 时逐行解析 SSE：`data: {...}` 提取 `choices[0].delta.content`，`data: [DONE]` 结束；实时统计 `first_token_ms` 与 chunk 数；
③ 原生 `tool_calls` 的 `id/name/arguments` 可能分散在多个 chunk，客户端按 `index` 增量聚合后再交给 `parse_native`；
④ 错误分类：429 / 500 / 502 / 503 / 504 与网络异常、流中断标记 `retryable=True`；400 / 401 / 403 / 404 立即失败；主循环对可重试错误按 0.5s / 1.0s / 2.0s 退避，共 3 次尝试；
⑤ `ScriptedLLM` 用于测试：按脚本返回预设输出，可注入流式分块、延迟与异常；`RuleLLM` 用于离线演示，不访问网络。

`StreamPrinter`（`cli.py`）：

① 标签感知状态机，按 `<thought>` / `<tool_call>` / `<final>` 分段处理跨 chunk 的标签与内容；
② 思考过程暗色（dim）实时输出，最终答案正常输出；`<tool_call>` 块只缓冲不显示，由主循环解析后以 `[tool] name(args)` 形式打印；
③ 只在样式切换时发送 ANSI 控制码，`finish()` 统一复位，避免同一段文字被分块切断样式；
④ 非 TTY 环境自动退化为带 `[info]` / `[answer]` 前缀的纯文本。

### 3.9 异常处理矩阵

| 场景 | 处理方式 |
|---|---|
| LLM 429 / 5xx / 网络错误 / 流中断 | 指数退避重试 3 次；仍失败则结束本轮并返回 `llm_error`，回滚本轮新增消息，不污染历史 |
| LLM 400 / 401 / 403 / 404 | 不重试，立即返回可读错误 |
| 模型输出格式非法 | 最多 2 次格式修复回灌；仍失败给兜底文案并保留 trace |
| 模型调用未知工具 | `{ok:false,error,hint}` 回灌，模型可改用可用工具 |
| 工具参数不合法 | Schema 校验拦截，错误与可用工具列表回灌 |
| 工具内部异常 | 捕获并转为 `tool_error` 结果，主循环继续 |
| 超过最大步数 | 追加收尾指令强制 final；仍失败用兜底文案，标记 `truncated` |
| 会话文件损坏 | 校验 `role` / `content` 等字段，非法则跳过并告警，不阻塞列表与其它会话 |
| 上下文超预算 | Turn 边界摘要 → 抽取式降级 → 硬截断 |
| 记忆抽取失败 | 静默吞掉并记 `memory_extract` 错误，不影响回答 |

### 3.10 Trace 与日志

每个 session 一份 JSONL：`data/traces/<session_id>.jsonl`，每行一个事件，带 `ts`、`turn_id`、`step`、`type`、`payload`。事件类型：

`memory_recall`（`query` / `hit_ids` / `recall_fallback` / `method`）、`memory_extract`、`compression`、`llm_request`、`llm_response`（`latency_ms` / `first_token_ms` / `chunks` / `text_preview`）、`parse_error`、`parse_fallback`、`retry`、`tool_call`、`tool_result`、`tool_error`、`turn_end`。

用 `/trace [n]` 可在 REPL 中直接查看最近 n 条事件；测试中对关键路径的事件序列做了精确断言。

---

## 4. 目录结构

```text
miniagent/                            # 仓库根目录
├── miniagent/                        # 核心包
│   ├── __init__.py / __main__.py     # 包信息、argparse 入口（chat / run / doctor）
│   ├── cli.py                        # Console、StreamPrinter、REPL、斜杠命令
│   ├── loop.py                       # AgentLoop 主循环与 Turn 状态机
│   ├── parser.py                     # 文本协议解析、原生 tool_calls 转换
│   ├── context.py                    # 上下文组装、压缩、硬截断
│   ├── memory.py                     # 长期记忆抽取、去重、召回
│   ├── session.py                    # Session / Message 与 JSON 持久化
│   ├── llm.py                        # OpenAI 兼容 SSE 客户端、ScriptedLLM、RuleLLM
│   ├── schema.py                     # 轻量 JSON Schema 校验
│   ├── trace.py                      # JSONL trace
│   ├── textutil.py                   # token 估算与分词
│   ├── config.py / errors.py         # 配置与异常
│   ├── knowledge/                    # 离线语料（随包打包）
│   │   ├── search_corpus.json        # 搜索语料（10 条）
│   │   └── docs/                     # read_docs 可读文档（3 篇）
│   └── tools/
│       ├── __init__.py               # ToolRegistry、ToolContext、@tool
│       ├── calculator.py / search.py / weather.py / todo.py / read_docs.py
├── tests/                            # 12 个测试文件，136 条用例（133 离线 + 3 live）
├── docs/
│   ├── 01-产品规划.md / 02-开发文档.md / 03-测试报告.md
│   └── AI_PROMPTS.md                 # AI Prompt 与问题解决记录
├── pyproject.toml
├── requirements.txt
├── .env.example
└── .gitignore                        # 忽略 .env、data/、缓存与 .workbuddy/
```

数据目录默认 `data/`（可用 `MINIAGENT_DATA_DIR` 或 `--data-dir` 覆盖）：

```text
data/
├── sessions/<user>/<session_id>.json
├── traces/<session_id>.jsonl
└── memory/<user>.json
```

---

## 5. Memory 召回时机与放置方式（必答项）

MiniAgent 的「记忆」分两层，职责不同：**会话摘要**属于当前 session，**长期记忆**跨 session、按用户隔离。

### 5.1 写入（抽取）时机

① 每轮正常产出 `final` 回答后，单独发起一次 LLM 调用（`purpose="memory"`），从「本轮用户输入 + 最终回答」中抽取关于用户的**长期稳定事实**：姓名、职业、所在城市、偏好、长期目标、重要约定；
② 一次性请求、临时信息、工具原始结果不进入长期记忆；
③ 抽取结果解析为 `[{"text": ..., "tags": [...]}]`，逐条校验非空且 ≤100 字；按「小写 + 去空白标点」归一化后去重，再写入 `data/memory/<user>.json`（原子写）；
④ 抽取失败（网络错误、JSON 非法、模型返回空）静默降级：记 `memory_extract` 错误 trace，不影响本轮回答；`MEMORY_ENABLED=false` 可整体关闭；
⑤ 每轮抽取是独立调用，不与主对话共用上下文，避免把抽取指令混进对话历史。

### 5.2 召回时机

① **每个用户 Turn 开始时召回一次**（`run_turn` 进入工具循环之前），query 是本轮原始用户输入；
② 整个 Turn 内无论调用多少次工具、循环多少步，都复用同一批 `memory_items`，**不在每一步重新召回**——避免同一轮内重复注入、保持请求前缀稳定、减少无谓计算；
③ 召回发生在上下文压缩之前，不依赖当前会话历史，因此新开一个 session 也能召回同一用户的历史偏好；
④ 召回结果记入 trace：`memory_recall {query, hit_ids, recall_fallback, method}`，便于排查「为什么模型记得/没记得」以及是否走了无命中回退。

### 5.3 召回算法

① 分词：ASCII 单词按 `[a-zA-Z0-9_]+` 提取，连续中文切成二元组（单字保留），query 与记忆文本（含 tags）共用同一分词器；
② 打分：`score = |query 词项 ∩ 记忆词项| + 0.25 × |query 实词单字 ∩ 记忆实词单字| + 0.5 × (任一 query 词项是记忆文本子串 ? 1 : 0)`，虚词（我/你/的/了/什么/谁…）不参与单字打分；
③ 只保留 `score > 0` 的条目，按 `score` 降序、`created_at` 降序排序，取前 `memory_top_k`（默认 3）；
④ **无命中回退**：query 能分出词项、但所有记忆 `score == 0` 且记忆库非空时，按 `created_at` 倒序取前 `memory_top_k` 条注入（trace 记 `recall_fallback=true`）。这样「我叫什么名字？」「你还记得我是谁吗？」这类不含事实词的自然追问也能拿到最近记忆；纯标点等无法分词的 query 不回退；
⑤ 选择词项重合而非 embedding：零外部依赖、离线可测试、打分过程可解释；局限是难以召回完全同义改写的表述，演进方向见第 8 节。

### 5.4 放置方式

召回结果放在 **system prompt 末尾的独立小节**，位于工具清单、输出协议之后：

```text
[system]
你是 MiniAgent，一个简洁、可靠的中文 AI 助手。当前日期：2026-12-22。
## 工具 ...
## 输出协议 ...
## 行为约束 ...
## 相关长期记忆
- 用户名叫小明，做后端开发
- 用户偏好简洁回答

## 本会话摘要（早期对话的压缩结果）
...
```

这样放置的原因：

① **不会被压缩逻辑误删或挪动**：压缩只作用于 `session.messages` 并更新 `session.summary`，system 每轮重新构建，长期记忆始终在场；
② **不占用对话历史配额**：记忆不插入 `messages`，不破坏 user/assistant/tool 的轮次结构，也不挤占最近对话原文的预算；
③ **不污染工具调用配对**：若把记忆塞成一条 `user` 消息，可能被误当作 Turn 边界或打乱 `tool_call` 与 `tool` 的配对；放 system 没有这个问题；
④ **与摘要职责分离**：长期记忆跨 session 共享，会话摘要仅属于当前 session；两者放在相邻的独立小节，模型能区分「用户长期事实」与「本次对话上下文」；
⑤ **指令与动态数据分离**：角色、工具、输出协议等静态指令在前，动态记忆在后，降低模型把记忆内容当成新指令的风险，也有利于前缀缓存；
⑥ **可观测**：`/memory` 可以直接看到当前长期记忆与会话摘要，测试 `test_build_messages_injection_order` 断言了注入顺序。

---

## 6. 配置项

| 环境变量 | 默认值 | 说明 |
|---|---|---|
| `LLM_API_KEY` | 空 | 模型密钥，只从环境变量 / `.env` 读取 |
| `LLM_BASE_URL` | `https://api.openai.com/v1` | OpenAI 兼容端点 |
| `LLM_MODEL` | `gpt-4o-mini` | 模型名 |
| `LLM_PROVIDER` | `openai` | `openai`（OpenAI 兼容端点）/ `mock`（离线规则桩，等价 `--llm mock`） |
| `LLM_MODE` | `auto` | `auto` / `text`（只用文本协议）/ `native`（优先原生 tool_calls） |
| `STREAM` | `true` | 是否启用 SSE 流式输出 |
| `MAX_STEPS` | `8` | 单轮最大工具步数（1–30） |
| `CONTEXT_BUDGET` | `6000` | 上下文估算 token 预算 |
| `MEMORY_ENABLED` | `true` | 是否启用长期记忆抽取与召回 |
| `MEMORY_TOP_K` | `3` | 每轮召回条数 |
| `MINIAGENT_DATA_DIR` | `data` | 数据目录 |
| `MINIAGENT_USER` | `default` | 用户标识（会话目录与长期记忆按用户隔离，非法路径字符会被清理） |
| `LLM_TEMPERATURE` | `0.2` | 采样温度 |
| `REQUEST_TIMEOUT` | `60` | 单次请求超时（秒） |
| `VERBOSE` | `false` | 更多运行信息 |

命令行参数（`--llm openai|mock`、`--no-stream`、`--data-dir`、`--user`、`--model`、`--session`、`--new`、`--verbose`）会覆盖对应配置。

---

## 7. 测试

```text
$ pytest
133 passed, 3 skipped
```

| 测试文件 | 用例数 | 覆盖重点 |
|---|---|---|
| `tests/test_parser.py` | 16 | 协议解析、容错、双层花括号、边界、native 转换 |
| `tests/test_schema.py` | 6 | Schema 校验各类型与约束 |
| `tests/test_tools.py` | 18 | 5 个工具的正常/异常/边界、复数与非法幂结果、session 隔离 |
| `tests/test_registry.py` | 8 | 注册、重名、未知工具、Schema 失败、OpenAI tools 格式、异常捕获、不可序列化结果、`@tool` |
| `tests/test_session.py` | 9 | 往返、排序、损坏文件、原子写、按 user 隔离、消息字段类型与 role 校验、null content 归一、用户标识清洗 |
| `tests/test_config.py` | 4 | `.env` 加载与不覆盖、非法值回退与钳制、Key 掩码、用户标识清洗 |
| `tests/test_context.py` | 10 | token 估算、压缩边界、抽取式降级、硬截断、单 Turn 超预算收敛、注入顺序、提示示例格式 |
| `tests/test_memory.py` | 11 | 去重、召回排序、自然追问召回、无命中回退、tags 容错、解析过滤、失败静默、开关、用户路径安全 |
| `tests/test_llm_stream.py` | 12 | SSE 分块、`[DONE]`、跨 chunk `tool_calls`、非法行跳过、流中断可重试、错误分类、模式转换 |
| `tests/test_loop.py` | 26 | 主循环全分支、修复消息不落历史、失败回滚、调用上限、重试、断流端到端重试、收尾、追问、隔离、记忆回退、trace |
| `tests/test_cli.py` | 13 | 流式状态机、斜杠命令、`/history 0`、`/trace 0`、REPL 端到端、doctor、离线运行、缺 Key 返回码 |
| `tests/test_live.py` | 3 | 真实模型直答、calculator 调用、流式输出（2026-12-22 对 `deepseek-v4.1-flash-1214` 验证通过） |

阶段 5 做了一轮真实复审：修复 7 个代码/健壮性问题、新增 21 条用例（含 1 条 live）、把 `test_compression_never_splits_tool_pairs` 的结构性弱点补强；7 组反例（变异）验证全部按预期变红，排除缓存与数据的干净副本复跑通过。随后接入真实模型（阿里百炼 `deepseek-v4.1-flash-1214`）验证：live 3 条通过，并发现并修复 2 个只有真实端点才能暴露的问题（tools 请求格式错误、系统提示示例双花括号导致模型照抄）。阶段 7 又在新上下文做了一轮独立验收，按验收报告修复了 1 项 P1（自然追问记忆召回）、3 项 P2（会话字段校验、解析修复与失败 Turn 残留历史、单 Turn 硬截断收敛）和 3 项 P3（`/trace 0`、文档一致性、语料打包），新增 10 条离线用例，当前覆盖率 87%。详细清单见 [docs/AI_PROMPTS.md](docs/AI_PROMPTS.md) 第 3 节与 [docs/03-测试报告.md](docs/03-测试报告.md)。

---

## 8. 设计取舍与已知限制

**取舍**

① **文本协议 + 原生 tool_calls 双模式**：默认 `auto`，既能展示完整解析与修复逻辑，也能对接真实模型的原生 function calling；
② **只引入 `httpx`**：用它做 SSE 流式传输与超时控制；其余（存储、分词、Schema 校验、CLI、trace）全部标准库实现，降低评审环境门槛；
③ **JSON / JSONL 存储**：便于直接打开查看与断言；会话写入原子替换，trace 追加写入；
④ **待办按 session 隔离、记忆按 user 共享**：贴合「多个窗口互不影响」与「跨会话记得用户」两个场景；
⑤ **记忆抽取独立调用且可关闭**：多一次模型调用换主流程干净、可解释、失败无感。

**已知限制**

① `search` 与 `weather` 使用离线 mock 数据，`RuleLLM` 仅用于无 Key 演示，真实回答质量取决于接入的模型；真实模型仅验证了 `deepseek-v4.1-flash-1214` 一个模型；
② 记忆召回基于词项重合 + 实词单字重合，无命中时回退到最近记忆，不做语义向量检索，同义改写或记忆条目过多时仍可能召回不准；
③ token 估算为保守启发式（中文 1 字 ≈ 1 token，其余 4 字符 ≈ 1 token），未使用模型 tokenizer；
④ 仅支持单进程 CLI，未做多进程并发写同一 session 的锁；无 Web UI；
⑤ 长期记忆全量加载、无自动淘汰，条目很多时需要增加容量上限或迁移到向量库；
⑥ 流式输出中途断开重试时，已经实时打印的半截文字无法从终端撤回，重试会重新输出完整答案（内部缓冲已丢弃，不会写入历史）。

---

## 9. 文档与 AI 使用记录

| 文档 | 内容 |
|---|---|
| [docs/01-产品规划.md](docs/01-产品规划.md) | 定位、场景、需求拆解、功能规格、验收标准、技术选型 |
| [docs/02-开发文档.md](docs/02-开发文档.md) | 数据结构、模块接口、解析算法、状态机、时序、存储格式、测试设计 |
| [docs/03-测试报告.md](docs/03-测试报告.md) | 测试结果、用例分布、验收对照、问题修复记录、已知限制 |
| [docs/AI_PROMPTS.md](docs/AI_PROMPTS.md) | 开发过程中使用的 AI Prompt、阶段门禁与 Review 记录（代码审查、测试审查、反例验证、覆盖率、交付核验）、问题解决记录与人工决策 |

本项目按「产品规划 → 开发文档 → 开发 → 测试 → 交付」流程推进；AI 工具参与文档撰写、代码实现与测试生成，需求约束、方案取舍与验收由人工把关，所有结论以可运行的测试与 trace 为准。
