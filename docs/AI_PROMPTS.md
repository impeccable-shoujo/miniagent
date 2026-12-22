# AI Prompt 与问题解决记录

> 文档版本：v1.1 ｜ 日期：2026-12-22 ｜ 阶段：交付（阶段 5/5）
> 相关文档：[产品规划](./01-产品规划.md) ｜ [开发文档](./02-开发文档.md) ｜ [测试报告](./03-测试报告.md) ｜ [README](../README.md)

---

## 1. AI 工具与分工

**使用的 AI 工具**

① **WorkBuddy**：AI 编程助手，用于读取题目文档、撰写设计文档、生成代码与测试、执行复审与命令验证。
② **飞书文档连接器**：读取笔试题目飞书文档原文（只读，未修改文档）。
③ **本地 Python 环境**（3.12.13，含 `httpx`、`pytest`；复审时临时安装 `pytest-cov`）：运行测试、覆盖率、冒烟与干净副本复现，作为所有结论的最终验证手段。

**分工原则**

① **人负责方向、门禁与取舍**：确定按「产品规划 → 开发文档 → 开发 → 测试 → 交付」推进；逐条确认规划假设；在阶段 5 要求补做真实的代码/测试复审、反例验证与交付核验；对结论负责。
② **AI 负责展开、实现与初稿**：把约束展开为可执行设计，按文档编写模块、测试与文档，遇到失败用例先定位根因再修复。
③ **不把「AI 说没问题」当结论**：每个门禁都以可复现命令与输出为准——`pytest`、覆盖率、变异验证、干净副本复跑、`doctor` 与 mock 冒烟。
④ **密钥边界**：不向 AI 提供真实 API Key，不写入代码；配置只通过环境变量与 `.env.example` 示例体现。

---

## 2. 开发流程与 Prompt 记录

整个任务按阶段推进，每次只做当前阶段；上一阶段的文档就是下一阶段的规格说明书。下表 Prompt 由当时的原始指令按原意整理，只调整表述清晰度，未新增或改变需求。

| 阶段 | 人工给 AI 的 Prompt | AI 产出 | 人工决策 / 验收 |
|---|---|---|---|
| 0. 读题 | `这是一份后端开发笔试题目：https://ucnk0qbix8zv.feishu.cn/docx/EB1HdbV2UotooNxSNFIcUjCanYd。先通读整份文档，梳理题目要求、约束与提交物，暂不开始实现。` | 读取飞书文档，提炼 Vibe Coding 与架构设计两部分要求、评分信号与提交物 | 确认背景无误，决定先做 Vibe Coding |
| 1. 产品规划 | `先做 Vibe Coding 部分。按「产品规划 → 开发文档 → 开发 → 测试」的流程推进；这一步只写产品规划，完成后先停下来给我确认。` | `docs/01-产品规划.md`：定位、场景、需求拆解、功能规格、异常矩阵、验收标准、目录规划、里程碑，以及 4 个待确认假设 | 逐条确认假设：1/2/4 采纳；**3 改为引入外部依赖做流式输出** |
| 1b. 规划修订 + 开发文档 | `假设 1、2、4 按你的方案定；假设 3 改为引入外部依赖并做流式输出。基于确认后的方案编写开发文档。` | 修订规划为 `httpx` + SSE 流式；编写 `docs/02-开发文档.md`：数据结构、解析算法、状态机、SSE 聚合、压缩与记忆、CLI、测试矩阵 | 确认设计无遗漏，批准进入开发 |
| 3. 开发 | `设计没问题，开始阶段 3 开发：按开发文档实现代码，并完成一轮冒烟验证。` | 20 个源码文件、`knowledge/` 语料、`pyproject.toml`、`.env.example`、`.gitignore`；完成 doctor、单轮、复合工具调用、多窗口 REPL 冒烟 | 查看冒烟输出，确认主流程与隔离生效 |
| 4. 测试 | `进入阶段 4：按开发文档的测试设计补齐用例并运行，失败项先定位根因再修复。` | 11 个测试文件 102 条用例；`pytest` 100 passed / 2 skipped；修复 4 个测试阶段问题；产出 `docs/03-测试报告.md` | 确认全绿与验收对照，认可已知限制说明 |
| 5. 交付初稿 | `继续阶段 5：完成交付物（README、AI Prompt 与问题记录），自检后推送到 GitHub。` | `README.md`、`requirements.txt`、`docs/AI_PROMPTS.md`；密钥扫描、git 提交并推送 GitHub | 审核后认为「AI 执行 → 确认 → 全绿」的叙事过弱，要求补真实 review |
| 5b. 复审与加固 | `按你提出的「阶段门禁与 Review 记录」方案修改：先做真实的代码审查与测试审查，再根据发现的问题调整文档与用例。` | 做一轮代码/测试真实复审：修复 7 个问题、补 21 条用例、7 组反例验证、覆盖率 86%、干净副本复跑；重写 `AI_PROMPTS.md` 第 3 节并同步文档 | 复核发现的问题、修复与验证证据，更新交付 |
| 6. 真实模型验证 | `这是我的阿里百炼 API Key（不要写入代码或仓库）。通过安全方式接入并检查是否有泄露风险，然后用 deepseek-v4.1-flash-1214 跑一遍真实模型测试。` | 通过本地 `.env`（gitignore）注入 Key；`pytest -m live` 首次暴露 R8（tools 格式 400）；修复后 live 3 passed，并跑通 run/chat/native/记忆召回；扫描密钥泄露风险 | 确认 Key 不入库、运行数据已清理；发现 2 个只有真实端点才能暴露的缺陷 |

**贯穿全程的硬约束（写进规划与开发文档，后续每次生成都要求遵守）**

① 不使用 langgraph / openhands / openclaw / PI 等 Agent 框架，核心 Runtime 自研；
② 代码中绝不出现真实 LLM API Key，只从环境变量读取；
③ 测试必须离线可跑，不依赖网络与真实 Key；
④ README 必须明确回答「memory 的召回时机与放置方式」；
⑤ 每个交付物都要能对应回题目要求，便于逐条验收。

**Prompt 组织方式上的经验**

① **先定规格再写代码**：产品规划与开发文档把接口、数据结构、状态机、边界用例先定死，编码阶段几乎不返工；测试直接对照开发文档第 8 节编写。
② **显式让 AI 暴露假设**：规划阶段要求 AI 把不确定的选择列成编号假设，由人确认或修改（本次改掉了「零依赖不做流式」）。
③ **阶段闸门**：每阶段结束停下来汇报，人工确认后再继续。
④ **复审要下「挑刺」指令**：阶段 5 不满足于「测试通过」，而是按下面的审查指令要求 AI 找具体缺陷、找测试缺口、做反例验证。

---

## 3. 阶段门禁与 Review 记录

原则：**门禁不看「AI 说完成了」，只看可复现的证据**；发现的问题必须写清位置、根因、修复与回归用例。没有发现也要写清检查了什么、依据是什么。

### 3.1 规划评审

| 检查项 | 结论 / 证据 |
|---|---|
| 题目约束是否全部落到需求 | R1–R11 对应主循环、工具、解析、Session、Context、异常、trace、测试、mock；见 `docs/01` 第 4 节 |
| 不确定决策是否显式暴露 | 4 条假设（待办作用域、记忆抽取、流式依赖、产品形态）；人工确认 1/2/4、修改 3 |
| 范围是否可控 | 明确不做 Web UI / HTTP 服务（R14 P2），产品形态定为 CLI |
| 流式方案是否闭环 | 假设 3 修改后同步更新 5.1、5.3、5.7、5.8、6、7、9 节与验收表，避免「规划说零依赖、实现却引 httpx」的分裂 |

### 3.2 开发阶段：自检清单与 Code Review

**审查指令（阶段 5 采用）**：`以资深后端/Agent 工程师视角 review 本仓库，只报告能定位到文件和函数/行号的具体问题，按阻断/重要/建议分级；重点检查主循环终止性、异常隔离、上下文压缩边界、SSE 聚合、安全（密钥/eval/路径穿越）、持久化原子性。不要泛泛而谈，先不要改代码。`

**开发自检清单（逐项核对代码与命令）**

| 检查项 | 检查方法 | 结果 |
|---|---|---|
| 约束合规：无 Agent 框架 import、无硬编码 Key、无 eval/exec | `grep` 全仓库 import 与 `sk-`；检查 `pyproject.toml` 依赖 | 通过；运行时仅 `httpx`；密钥只读环境变量 |
| 主循环终止性 | 读 `loop.py`：`max_steps`、解析修复上限 2 次、总调用上限 `max_steps+2`、强制收尾兜底 | 通过；有对应 4 条用例 |
| 异常不污染历史 | 读 `loop.py` 的 `llm_error` 分支：不追加 assistant 消息；对比 `test_non_retryable_llm_error_preserves_session` | 通过 |
| 上下文压缩边界 | 读 `context.py`：切分点只在真实 user 消息、保留最近 ≥4 条；反例验证 M1 | 通过（测试已加强，见 3.3） |
| 工具安全与错误隔离 | 读 `tools/`：Schema 前置校验、未知工具/异常回灌、calculator AST 白名单、read_docs 路径校验 | 发现 R1（复数结果序列化逃逸），已修 |
| 存储与用户隔离 | 读 `session.py` / `memory.py` / `config.py`：原子写、ID 校验、按 user 隔离、路径拼接 | 发现 R2、R3、R5，已修 |
| 配置解析 | 读 `config.py`：`.env` 只补缺失、布尔/整数解析与钳制 | 发现 R7（非法布尔静默为 False），已修 |
| SSE 流式与聚合 | 读 `llm.py`：逐行解析、跨 chunk `tool_calls` 按 index 聚合、错误分类；补端到端断流用例 | 通过；补 2 条测试（见 3.3） |
| 流式渲染状态机 | 读 `cli.py`：标签跨 chunk、ANSI 样式只在切换时发送、非 TTY 降级；反例验证 M4 | 通过 |
| CLI 边界 | 读 `cli.py` 斜杠命令与 REPL | 发现 R6（`/history 0` 显示全部），已修；补 REPL 端到端用例 |
| 真实端点请求体 | 用真实 Key 跑 `pytest -m live`，读 trace 中的 `parse_error`/`llm_response` | 发现 R8（tools 格式 400，阻断）、R9（提示模板双花括号导致模型照抄），已修并补用例 |

**复审发现并修复的 9 个问题**

| 编号 | 问题（复现） | 定位 | 修复 | 回归测试 |
|---|---|---|---|---|
| R1 | `calculator` 算 `(-1) ** 0.5` 返回复数 → `json.dumps` 抛 `TypeError` 并逃出 `ToolRegistry.execute`，会打断整个 Turn/CLI | `tools/calculator.py::run`、`tools/__init__.py::execute` | 拒绝非实数/非有限结果，捕获 BinOp 数学异常；成功结果序列化也纳入异常保护 | `test_calculator_rejects_non_real_and_invalid_power_results`、`test_unserializable_result_is_converted_to_failure` |
| R2 | `--user bob` 能列出 alice 的会话，与 README `sessions/<user>/` 不一致 | `session.py::SessionStore.__init__` | 目录改为 `sessions/<safe_user>/` | `test_sessions_isolated_by_user` |
| R3 | 会话 `messages` 为非 dict 元素/字符串时 `load()` 抛 `AttributeError`，`list()` 仍展示坏会话 | `session.py::Session.from_dict/load/list` | 校验字段类型、钳制 `summarized_until`、统一转 `SessionCorruptError` 或告警跳过 | `test_malformed_session_fields_raise_corrupt_error` |
| R4 | 记忆 `tags: null` 抛 `TypeError`；`tags: "abc"` 被拆成单字符 | `memory.py::parse_memory_items` | 仅接受列表，过滤非标量与空标签 | `test_parse_memory_items_handles_invalid_tags` |
| R5 | `--user "../../evil"` 可让记忆/会话文件逃出数据目录 | `config.py`、`session.py`、`memory.py` | 新增 `safe_user()` 清洗路径字符并限长 40 | `test_safe_user_strips_path_characters` 等 3 条 |
| R6 | `/history 0` 因 `[-0:]` 返回全部历史 | `cli.py::handle_command` | `count > 0` 才遍历 | `test_history_zero_shows_nothing` |
| R7 | `STREAM=maybe` 被当成 `False` | `config.py::_env_bool` | 非法值回退默认值 | `test_invalid_env_values_fall_back_and_clamp` |
| R8 | 真实调用全部 400 `only function tools are supported`，`run_turn` 返回 `llm_error` | `tools/__init__.py::ToolRegistry.schemas` 返回裸 schema，未包 `{"type":"function","function":{...}}` | 改为标准 OpenAI tools 格式 | `test_schemas_use_openai_tools_format`、`test_native_mode_tool_calls` |
| R9 | 真实模型输出 `<tool_call>{{...}}</tool_call>`，触发一次 `parse_error` 修复；每次工具调用多一次往返 | 系统提示模板沿用 `.format()` 风格双花括号，但实际用 `.replace()` 渲染，示例原样发给模型 | 模板改单层花括号；解析器剥离多余的 `{{}}` 一层 | `test_system_prompt_example_uses_single_braces`、`test_double_brace_tool_call_tolerated` |

> 说明：R1、R8 是阻断级问题（可让主循环崩溃 / 真实请求全失败），其余为健壮性/一致性问题；复审前均无对应测试，修复时同步补了回归用例。R8 特别说明：离线 123 条用例全绿时真实端点一次请求都过不去，mock 无法替代真实服务端验证。

### 3.3 测试阶段：用例审查

**审查指令（阶段 5 采用）**：`审查 tests/ 的有效性：① 每条用例对应哪条需求；② 哪些断言可能永真或只测实现细节；③ 哪些失败路径和边界没有用例；④ 是否依赖网络、时间或执行顺序；⑤ 如果故意破坏实现，哪些用例不会失败。输出缺口清单与建议，先不要改。`

**用例审查清单**

| 审查维度 | 检查内容 | 结论 |
|---|---|---|
| 需求映射 | 题目每条要求至少一个正向用例 + 失败路径用例 | 映射完整（见测试报告第 3 节）；补齐了 REPL、`.env`、断流重试等缺口 |
| 断言有效性 | 断言行为/契约而非内部实现；避免永真断言 | 抽查发现 `test_compression_never_splits_tool_pairs` 结构偏弱（见下）；其余断言均验证消息序列、工具结果、trace 事件等外部可观察行为 |
| 失败路径与边界 | 未知工具、参数错、解析失败、超步数、不可重试错误、损坏文件、非法路径、非实数计算 | 阶段 4 已覆盖大部分；复审补了损坏会话字段、tags 异常、复数结果、不可序列化工具结果、`/history 0`、流中断重试 |
| 离线与确定性 | 不访问网络；不依赖真实时间/随机顺序；重复运行结果一致 | 通过；仅 `test_live.py` 标 `live` 且无 Key 自动跳过；`test_list_sorted_by_updated_at` 用 20ms 间隔保证排序 |
| 隔离与独立性 | 每个用例用 `tmp_path`，不共享全局状态；`ScriptedLLM` 按脚本消费 | 通过；`cfg_factory` 不读真实 `.env`（`Config(...)` 直接构造） |
| 跳过项说明 | 跳过原因与运行方式明确 | `live` 3 条因无 `LLM_API_KEY` 跳过；运行方式写入 README 与测试报告 |
| 测试有效性（反例） | 故意破坏实现，确认测试会失败 | 7 组变异全部变红；其中 M1 首次误绿，暴露并修复了用例弱点（见 3.4） |

**审查发现并处理的测试问题**

① 阶段 4 修复的 4 个问题：ANSI 样式分块重置（实现缺陷）、抽取式摘要后硬截断的 trace 断言、trace 序列漏 `memory_recall`、记忆召回 query 歧义（详见测试报告 4.1）。
② **压缩配对用例结构性偏弱**：`test_compression_never_splits_tool_pairs` 原用 8 个工具轮，每轮 4 条消息，`len-4` 恰好是 user 消息；即使把 `_turn_boundaries` 改成「每条消息都是边界」，切分点仍碰巧合法，变异 M1 首次误绿。改为 7 个工具轮 + 1 个普通轮后，M1 立即变红。
③ **声明缺直接证据**：README 称「整个 Turn 只召回一次记忆」，原用例只在 trace 序列里隐含；补 `test_memory_recalled_once_and_reused_across_steps` 断言多步工具循环只记 1 次 `memory_recall` 且每次 LLM 调用的 system 都含记忆。
④ **断流重试只有分段单测**：补 `test_mid_stream_error_is_retryable`（客户端层）与 `test_mid_stream_failure_retried_end_to_end`（主循环端到端，第一次 SSE 输出半截后抛 `httpx.ReadError`，第二次成功，断言 `retry` 事件与 2 次 `llm_request`）。
⑤ **覆盖率盲区**：新增 `tests/test_config.py`（`.env` 解析等）、`test_run_chat_repl_end_to_end`（真实 REPL 循环）、`test_malformed_sse_line_is_skipped`、`test_calculator_constants_and_unary_ops` 等；`test_live.py` 从 2 条扩到 3 条（增加流式冒烟）。
⑥ **未验证风险**：3 条 `live` 用例因无真实 Key 未运行，如实保留在已知限制中，不把「离线全绿」等同于「真实模型可用」。

### 3.4 反例（变异）验证

在临时副本中逐个破坏关键实现，运行对应测试后还原；预期全部变红。结果如下：

| 编号 | 变异 | 目标测试 | 结果 |
|---|---|---|---|
| M1 | 压缩切分不再限定 Turn 边界（`if True`） | `test_compression_never_splits_tool_pairs` | 🔴 首次误绿 → 加强用例后变红 |
| M2 | 工具异常不再捕获（改为只捕 `KeyError`） | `test_handler_exception_is_captured` | 🔴 失败（`RuntimeError` 冒出） |
| M3 | 关闭 LLM 重试（`attempts = 1`） | `test_retryable_llm_error_then_success` | 🔴 失败 |
| M4 | 流式样式每个 chunk 重置 | `test_stream_printer_thought_tool_final_across_chunks` | 🔴 失败 |
| M5 | 记忆去重失效（去掉 `key in seen`） | `test_add_dedupes_normalized_text` | 🔴 失败（`2 == 1`） |
| M6 | 会话目录退回全局共享 | `test_sessions_isolated_by_user` | 🔴 失败 |
| M7 | 移除复数结果拦截 | `test_calculator_rejects_non_real_and_invalid_power_results` | 🔴 失败 |

**结论**：7 个关键机制（压缩边界、工具异常隔离、LLM 重试、流式样式、记忆去重、用户隔离、计算结果校验）都有能真正抓 bug 的用例；M1 的第一次误绿说明「测试全绿」本身不能证明测试有效，必须做反例验证。

### 3.5 覆盖率（`pytest --cov=miniagent --cov-report=term-missing`）

| 范围 | 覆盖率 | 说明 |
|---|---|---|
| 总计 | **86%**（1898 语句 / 258 未覆盖） | 复审前 84%（1863 / 307），新增用例后提升 2 个百分点 |
| `loop.py` / `context.py` / `memory.py` / `session.py` | 95% / 96% / 96% / 99% | 核心链路覆盖充分 |
| `tools/__init__.py` / `parser.py` / `cli.py` / `config.py` | 100% / 85% / 85% / 96% | CLI 未覆盖主要是 REPL 的 EOF/Ctrl+C 与 `/memory`、`/trace` 展示分支 |
| `llm.py` | 67% | 未覆盖主要是 `RuleLLM` 离线演示桩的中文规则分支与 SSE 异常兜底分支 |
| `calculator.py` / `trace.py` / `read_docs.py` / `search.py` | 79% / 81% / 91% / 92% | 未覆盖为部分错误分支与落盘失败静默分支 |

未追求 100%：`RuleLLM` 是演示桩而非评分核心；CLI 交互中断分支收益低；关键路径与异常分支已有用例和反例验证。

### 3.6 交付核验

| 检查项 | 方法 | 结果 |
|---|---|---|
| 干净副本可运行 | 排除 `.git`、`data/`、`.workbuddy/`、缓存的本地副本，以及从 GitHub 克隆到临时目录的副本中运行 `pytest`、`doctor`、mock `run` | 全绿；doctor 显示 5 个工具、语料就绪；mock `run` 返回 328 |
| 密钥与隐私 | 全仓库扫描 `sk-` 与硬编码 key；检查 `.gitignore`、`.env.example`、`doctor` 输出；检查 git 追踪文件/历史/运行数据目录是否出现真实 Key | 无真实 Key；`.env` 被 gitignore 且未被追踪；`data/`、`.workbuddy/` 已忽略；`doctor` 只显示掩码；trace/session/memory 不含 Key |
| 真实模型验证 | 本地 `.env` 注入百炼 Key 后运行 `pytest -m live`、`run`（auto 流式 / native）、多窗口 `chat` 与记忆召回 | live 3 passed；R8/R9 修复后无 `parse_error`；native 正常；跨会话记忆召回成功；首 token 约 0.6–0.9s |
| 文档与代码一致 | 交叉核对 README / 规划 / 开发文档 / 测试报告中的数字、路径、依赖、命令 | 修正 4 处不一致：旧「零第三方依赖」表述、`python-dotenv` 旧描述、会话路径缺 `<user>`、用例数 87/102 与写死的测试耗时 |
| 必答项一致 | 对照 README 第 5 节 memory 召回时机/放置位置与 `loop.py`/`memory.py`/`context.py` 实现及测试 | 一致；新增多步复用用例佐证 |
| Git 状态 | `git status`、提交并推送公开仓库 | 推送后工作区与 `origin/main` 同步 |

### 3.7 门禁结论与未验证项

**已通过**：离线测试 123 passed / 3 skipped；覆盖率 86%；7 组变异全部变红；干净副本复跑通过；无密钥泄露；文档一致；真实模型（`deepseek-v4.1-flash-1214` @ 阿里百炼兼容端点）live 3 passed，auto 流式 / native / 多窗口 / 记忆召回均通过。

**未验证 / 已知风险**：① 真实模型只验证了一个厂商的一个模型，其他模型的协议遵循率未验证；② 流式中断重试会重新输出完整答案，已打印的半截文字无法撤回（历史不受影响）；③ 未做多进程并发写同一 session 的锁。

---

## 4. 产品内置的 AI Prompt

Agent 运行时本身依赖三类 Prompt，均以中文编写、约束输出格式，定义在源码常量中。

### 4.1 主对话 System Prompt（`miniagent/context.py`）

```text
你是 MiniAgent，一个简洁、可靠的中文 AI 助手。当前日期：{date}。

## 工具
{tool_section}        # 由 ToolRegistry.render_for_prompt() 自动生成；native 模式替换为一句说明

## 输出协议（必须严格遵守）
每次回复只能是以下两种形式之一，不要输出协议之外的多余文字：
1. 需要调用工具时：
<thought>你的简短思考过程</thought>
<tool_call>{"name": "工具名", "arguments": {参数对象}}</tool_call>
（同一轮可连续输出多个 <tool_call> 块）
2. 直接回答或已获得足够信息时：
<thought>你的简短思考过程</thought>
<final>给用户的最终回答</final>

## 行为约束
- 需要计算、查天气、搜索、读写待办、读文档时必须调用工具，不要编造工具结果。
- 工具返回 ok=false 时，根据 error 和 hint 修正参数或向用户说明原因。
- 最终回答简洁、直接，使用中文。
```

运行时会在末尾按需追加 `## 相关长期记忆` 与 `## 本会话摘要` 两个小节（放置原因见 README 第 5 节）。

**设计要点**

① 工具清单从注册表动态渲染，新增工具不需要改 Prompt；
② 协议给出两种互斥形式与完整示例，减少模型输出自由文本导致解析失败；
③ 明确「工具失败时依据 error/hint 修正」和「不编造工具结果」，与错误回灌机制配套；
④ 思考过程要求「简短」，控制上下文膨胀。

### 4.2 上下文压缩 Prompt（`COMPRESS_PROMPT`）

```text
你是一个对话摘要器。请把给定的早期对话压缩成一段简洁的中文摘要，供后续对话继续使用。
要求：
- 保留用户目标与偏好、已确认的事实与结论、待办或未完成事项、重要工具结果中的关键数值；
- 丢弃寒暄、重复内容和无关细节；
- 300 字以内，只输出摘要正文，不要任何前缀或解释。
```

用户消息格式为「已有摘要：… / 需要压缩的对话：…」。压缩失败时自动降级为抽取式摘要（每条消息取首行前 120 字），不阻塞主流程。

### 4.3 长期记忆抽取 Prompt（`EXTRACT_PROMPT`）

```text
你是一个用户记忆抽取器。请从下面这轮对话中抽取关于用户的长期稳定事实（例如姓名、职业、所在城市、偏好、长期目标、重要约定）。
不要抽取一次性请求或临时信息。
只输出 JSON 数组，每项形如 {"text": "事实描述", "tags": ["标签"]}；没有可抽取的内容时输出 []。不要输出其他文字。
```

**设计要点**

① 明确「长期稳定事实 vs 一次性请求」的边界；
② 只允许 JSON 数组输出，解析器去代码围栏后截取 `[` 到 `]`，逐条校验非空、≤100 字，`tags` 非列表时忽略；
③ 抽取是独立调用，与主对话隔离；失败静默并记 trace。

---

## 5. 人工决策记录

| 决策点 | 可选项 | 最终选择 | 理由 |
|---|---|---|---|
| 待办作用域 | 按 session / 按 user | **按 session** | 贴合题目「两个窗口互不影响」；待办属于当前对话任务 |
| 长期记忆抽取 | 独立 LLM 调用 / 合并进主对话 | **独立调用，可开关** | 不污染主对话历史；失败静默；`MEMORY_ENABLED=false` 可关闭 |
| 运行时依赖 | 纯标准库 / 引入 `httpx` | **引入 `httpx` 做 SSE 流式** | 流式体验是明确需求；其余仍用标准库 |
| 产品形态 | CLI / Web UI | **CLI REPL + `run` + `doctor`** | 题目未要求 UI，CLI 最利于评审快速运行与验证 |
| 输出协议 | 只用原生 function calling / 只用文本协议 | **文本协议为主，兼容原生 `tool_calls`** | 文本协议展示解析与容错；native 模式兼容真实模型 |
| 记忆召回方式 | 词项重合 / embedding | **词项重合** | 零额外依赖、离线可测、可解释；局限与演进方向写入 README |
| 复审方式 | 只看测试通过率 / 做代码与测试 review + 反例验证 | **后者** | 测试通过不等于测试有效；M1 误绿证明反例验证有必要 |
| 流式中断 UX | 不处理半截输出 / 复杂终端回滚 | **记录为已知限制** | 终端回滚跨 TTY 不可靠；内部缓冲与历史已正确丢弃，不影响结果 |

---

## 6. 复盘

**做得好的地方**

① 先写规划与开发文档，把输出协议、状态机、压缩边界、记忆位置提前定死，编码阶段几乎无返工；
② 阶段 5 没有停在「100 passed」，而是做真实复审，抓到 1 个阻断级崩溃（复数结果）、3 个隔离/健壮性问题与 1 个测试结构性弱点；
③ 反例验证证明了测试有效性，并暴露出「测试结构碰巧通过」的隐蔽问题；
④ 交付前做了文档一致性、密钥扫描与干净副本复跑，修正了 4 处会被面试官抓到的细节不一致；
⑤ 接入真实模型后又抓到 2 个离线全绿也暴露不了的问题（R8 tools 格式 400、R9 提示模板双花括号），并在 trace 中确认修复后不再触发解析修复。

**可以改进的地方**

① 真实模型只验证了一个厂商的一个模型，其他模型的协议遵循率与解析修复触发率未验证；
② 流式中断重试的终端体验可改进（如重试前打印提示或使用终端清行控制符）；
③ 词项召回对同义改写不敏感，可增加记忆容量上限与可选向量召回；
④ token 估算为启发式，接入真实模型后可换用对应 tokenizer；
⑤ 可把反例验证脚本固化为仓库内工具（当前在临时副本中执行，未入库）。

**AI 使用边界说明**

本项目为 Vibe Coding 题，AI 工具参与了文档撰写、代码实现、测试生成与复审执行；需求理解、方案取舍（流式依赖、待办作用域、记忆策略、复审要求）、门禁验收和最终仓库内容由人工确认。所有功能结论均以离线测试、覆盖率、反例验证、mock 冒烟与 trace 记录为依据，不依赖 AI 的自述。

---

## 7. 复现命令

```bash
python -m pytest -q                                    # 123 passed, 3 skipped
python -m pytest --cov=miniagent --cov-report=term-missing   # 覆盖率 86%（需 pytest-cov）
LLM_API_KEY=... python -m pytest -m live -q            # 真实模型冒烟（3 条）
python -m miniagent doctor                             # 配置/工具/语料自检
python -m miniagent run "算一下 (128 * 37 + 512) / 16" --llm mock --no-stream
python -m miniagent chat --llm mock                    # 多窗口演示
```
