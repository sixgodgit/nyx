**M2：连续交互实施方案**

进度以 [PLAN.md](../../PLAN.md) 为准。M2-01 已在 `codex/m2-continuous-interaction` 开发有界工作记忆。M1 和 LANG-06 的文本/启动路径技术前置已随 7.26.1 发布。真机语音和模型利用率单独验收。 [语言验收](../language-acceptance.md)

目标：让相关记忆在宿主支持的时机自动进入当前任务/对话，并验证它实际被应用。

2026-11-26 已补充 [跨厂商实时语音接入调查与方案](m2-voice-memory.md)：核对当前手机、桌面与插件源码，
区分开场记忆、模型工具调用、自动转写调度与生成前闸门。现有插件相关测试 297 项通过；
随后手机 GPT-Live 自动召回及断句修复已随 iOS build 296 发布。跨厂商统一调度、Watch 和桌面逐轮召回以及实机应用仍待验收。 [iOS 2.6.0 build 296](https://github.com/kaishi00/hermes-conduit/releases/tag/ios/v2.6.0-build-296)

| 子任务 | 实施方案 | 验收 |
| --- | --- | --- |
| M2-01 | 有界工作记忆保存任务、指代、场景版本、未完成事项和已注入证据 | 跨任务隔离，重启/结束生命周期明确，长期回放可重现 |
| M2-02 | 稳定转写片段触发预取，协商启动/回答前/会话追加等宿主能力 | 在一个真实支持的客户端验证，不能仅用 HTTP 成功代替真机效果 |
| M2-03 | 维护最新 session/turn/revision，处理取消、场景变化和遗忘失效 | 迟到结果与旧修订不跨轮应用；不把 M1 的关联检查称作自动调度 |
| M2-04 | 最终转写、修订、重试、断线和通话结束归档共享幂等身份 | 原始输入可审计，多次投递不导致重复晋升，归档能对账 |
| M2-05 | 记录生成/发送/应用确认，跟进策略有偏好、去重及冷却 | 回答引用正确证据，误跟进与无关注入可量化；不推断未观测到的模型利用 |
| M2-06 | 在 Pulse 常规报告中将当前信息与旧兴趣相关联 | 主动选择主题，限定档案和证据，允许沉默，保留既有反馈及去重 |

**M2-01 宿主契约**

`WorkingMemory` 由可信的进程内宿主使用一个已授权的 `StoreContext` 和会话 ID 创建。每个实例保留一个活跃任务，其状态包括任务 ID、场景与场景版本、一个指代焦点、最多 16 个待办来源和最近 32 个已发送的有源证据 ID。宿主负责确定任务和焦点；焦点可用前一轮 `ContextPacket.evidence` 中的 `source_mem_id`。Nyx 继续通过原有指代规则、语言路由和预算做召回。

```python
from nexsandglass.runtime import RecallRequest, WorkingMemory, recall_request

# store is the authorized StoreContext. canonical_id refers to a trusted record.
work = WorkingMemory(store, "session-1")
task = work.activate("find-keys", scene_id="kitchen", scene_version=2, focus_id=canonical_id)
request = RecallRequest(
    "它放在哪儿？",
    session_id="session-1",
    task_id=task.task_id,
    scene_id=task.scene_id,
    working_version=task.version,
    turn_id="turn-4",
    token_budget=600,
)
packet = recall_request(request, working_memory=work)
if work.can_send(request, packet):
    send(packet.text)
    work.record_sent(request, packet)
```

- 真实宿主在发送前传入自己最新的请求。`record_sent` 由传输成功后的宿主调用，表示发送记录。模型是否采用仍由后续验收单独测量。
- 焦点和待办使用当前档案中的 canonical ID。已遗忘、缺失或不可信的焦点和待办不会进入工作上下文。最长 1000 字符的完整焦点可供查询扩展；过长时返回 `working_focus_unavailable`。工作模式由当前任务生成查询上下文，请求应省略 `context`。
- 切换任务、更新场景、恢复旧任务均调用 `activate()`，生成新的工作版本。旧请求和等待中的结果随版本失效。`finish_task(version)` 仅清除相应任务，`close()` 结束本地会话。重启后宿主可以从可信来源重放任务输入，重新核对来源并生成新版本。工作状态及发送记录仅驻留内存，历史回放不重新发送旧证据。
- `pending_evidence()` 提供与当前任务绑定的待办来源引用，呈现仍需要宿主按适用时机和预算决定。显式任务状态仍由宿主维护。

**Hermes 相邻轮次接入**

Hermes 的 `on_turn_start` 和 `prefetch` 已接入一轮指代续接。上一轮最终渲染结果只有一条可信、能定位到原始记录的检索证据时，Nyx 将来源 ID 作为临时焦点。例如上一轮问「我提过备用铜钥匙吗？」，同一说话人下一轮问「它放在哪儿？」或 “Where is it now?”，Nyx 重新读取该条完整原话，附上原日期，按本轮预算渲染。它提供上次记录的观察，当前物理位置仍需新证据确认。

目前仅识别有限的完整中英文追问。其他问法、不同说话人、间隔多轮或来源不唯一时沿用普通召回。启用主人名单或宿主提供作者信息时，续接要求可核对的作者 ID；无作者信息且未配置名单的档案沿用 Hermes 单用户约定。焦点限用一次，档案重绑、会话结束、回退或切换会清除它。Hermes 返回的是生成好的上下文，模型实际采用仍待通话或对话评测。

**GPT-Live 通话内续接**

手机端为每次连接生成随机通话 ID，为每句用户转写分配轮次 ID 和递增修订号。只有上一句的完整记忆成功进入当前连接的发送队列时，客户端才发送上一修订号。notifier 在当前档案下将这些字段传给支持该参数的提供方。旧客户端和旧提供方仍可逐轮检索。

Nyx 仅在上次返回一条可信原始记录时保留其 ID。相邻追问如 “What was that again?” 会重新核对来源与字节预算。不同通话、同一句改口、旧修订、已遗忘来源或缺少入队标记都会使这次指代续接返回空。每个提供方最多保留 32 个通话条目，焦点有效期为 120 秒。

**M2-03 并发与回放**

从 7.34.0 起，Nyx 在等待档案锁前登记已验证的通话修订。更高的修订使同一通话的旧请求失效，即使新请求随后等锁超时，也不会恢复旧焦点。重复及倒序请求直接返回空。Hermes 通知会话结束、切换或回退时，排队中和检索中的旧请求都失效。客户端仍须核对权限、连接和最新转写。尚未到达 Nyx 的改口和挂断只能由宿主处理，已交付的上下文无法撤回。

在已安装测试依赖的环境中，指定三个可信源码检出目录并确保 Swift 6 的 `swiftc` 在 PATH 中，可重放三端协议。

```bash
HERMES_AGENT_SRC=/path/to/hermes-agent \
CONDUIT_NOTIFIER_SRC=/path/to/hermes-conduit-notifier \
CONDUIT_APP_SRC=/path/to/hermes-conduit \
python tests/integration/voice_budget_check.py --json /tmp/nyx-voice-report.json
```

省略 `CONDUIT_APP_SRC` 时只运行 Python 侧检查。完整回放编译 Conduit 的 GPT-Live 协调器和协议编码器，将其查询交给进程内 notifier HTTP 路由与真实 Nyx 提供方。测试使用临时档案、合成事实、模拟时钟和发送队列。重连、超时发生在查询已经返回但尚未交给协调器的时刻。7 轮中应有 3 次模拟入队，每次均保留原话及限定条件，GA 与 frameless 各编码成单条静默消息。报告中 `delivery_ack` 和 `model_use` 保持未知。

真机验收仍需在 iPhone 的 ChatGPT 订阅通话中，分别记录转写定稿、请求返回、客户端入队与回答是否保留原始限定条件，区分首句与后续轮次。

ChatGPT 订阅 GPT-Live 与公开 Realtime API 分开建能力矩阵。无法暂停回答时明确采用追加、下一轮生效或澄清策略，不能承诺每次回答前召回完成。临时 ASR delta 留在短期状态；稳定修订按明确规则落盘。

对照固定模型、工具、token 和记忆数据，分别评测必要事实可见率、过时事实使用、无关注入、迟到应用、跟进打扰、转写错误和端到端延迟；包含中英四向及混说。

功能按宿主 capability 开关；调度异常时退回已验证的启动记忆/显式查询，并保留幂等对账数据。M3 复用任务与状态版本接口，独立验证动态环境收益。

**M2-04 保存通话与重复投递**

7.35.0 在可信宿主显式选择 `conduit.voice-archive.v1` 时，使用 Conduit 已保存的 `platform_message_id` 核对最终转写。该字段由通话存档编号和片段序号组成。通话中用于检索的连接编号、修订号和转写草稿都不会触发这条写入路径。普通聊天中的相同文本或相同字段也不会启用该协议。

- [配套 notifier](https://github.com/kaishi00/hermes-conduit-notifier/pull/1819) 核对提供方声明和 Hermes 的接口能力，将每轮涉及的角色与回执交给 `MemoryManager.sync_all`。正文沿用 Hermes 的原通道。独立通话结束时只核对回执。附着在聊天中的通话仅处理新增片段，保留聊天会话。旧宿主继续使用原有的写入流程。
- Nyx 在当前授权档案内核对编号与顺序，先在 `nyx.db` 预留回执，再执行凭证脱敏、原文记录和长期记忆判断。同一侧相邻片段可以共享一个原文 ID。原文插入与回执绑定共用一次数据库事务。回执表不保存正文或原始通话编号，只保留编号摘要、角色、处理批次、状态和来源 ID。遗忘后保留识别重投所需的回执。
- 同一编号以首次保存为准。重投不会覆盖原文或再次晋升。宿主应在保存前确定最终文本，更正已保存的内容走现有更正流程。重连后沿用存档编号和原序号才能识别重投。更换存档编号、丢失回执库或旧插件缺少回执时无法保证跨路径去重。
- 可信宿主可调用 `provider.voice_archive_status(messages)` 查看片段数量。返回的 `recorded`、`filtered`、`forgotten`、`missing`、`review` 分别表示完成、已过滤、已遗忘、未收到和待核对。开场白和未得到回应的末句可能没有配成一轮。发生中断、同侧部分重叠或未收到投递时，结束回调不会猜测缺失的正文并补写。系统不保证每次都能送达。
- 主动导入 Hermes 的桌面会话历史时，Nyx 按保存的片段逐条核对。旧记录缺少回执关联时保留同角色、相同处理后文本、相差一天内的兼容检查，无法据此还原旧编号。待核对的记录会拦住导入进度。请先保留原会话和档案备份，核对中断点、原始记录和晋升结果，避免清除回执强行重放。

在安装测试依赖的环境中可用临时档案重放通话保存。需要支持协议的 notifier 源码。脚本调用实际的保存函数和 Hermes 工作线程，控制投递次数，使用合成文本，不需要连接真实电话或模型。

```bash
HERMES_AGENT_SRC=/path/to/hermes-agent \
CONDUIT_NOTIFIER_SRC=/path/to/hermes-conduit-notifier \
python tests/integration/voice_archive_check.py --json /tmp/nyx-voice-archive.json
```

**M2-05 请求回执与跟进冷却**

7.36.0 在兼容的 Hermes 上注册请求前、响应后及错误回调。完整的系统块或本轮记忆块必须匹配同一档案和会话的请求，收到对应响应后才能记录已应用。重试会替换旧匹配。记忆块被截断、会话归属不明确或回调缺失时，保留未知。GPT-Live 的上一修订号最多确认上一轮已入队。模型实际采用的证据仍需单独评审。

- 启用 `nyx-commands` 后用 `/nyx delivery` 查看当前聊天的计数。每个提供方最多保留 128 个带证据的最终上下文，确认窗口为生成后 120 秒。只在进程内保留诊断，切换会话或重新初始化时清空。详见[回执接口](../host-context.md#trace-boundary)。
- 仅对已确认应用且仍然有效的待跟进事件开始冷却。事件摘要绑定类别、主体、已识别的名称和日期区间。同一来源里的不同事项可以独立冷却，共用一句原文的事项会一起隐藏。无法区分的同类同日事件可能合并。沿用现有偏好开关，不主动发送通知。默认 24 小时，可用 `followup_cooldown_hours` 调整为 0 至 168 的整数，0 表示关闭冷却。
- 老宿主及仅升级 Python 包的旧目录入口可能没有回调。回执缺失、暂停记录或存储繁忙时不会为这次应用写入冷却时间。冷却只影响之后生成的主动提示，无法撤回宿主缓存的旧内容。手动查看、开场预览或预算排除均不触发冷却。
- [离线评测](../interaction-eval.md)分别计算事实可见率、回答采用、过期事实、无关注入、迟到、跟进打扰、转写错误和延迟，并报告缺失观测。内置样例用于验证评分口径，不代表真实语音或模型表现。

复测真实 Hermes 代码的事件分发和离线评分可使用以下命令。第一条在临时档案中模拟请求与响应，第二条使用预先标注的合成样例。

```bash
HERMES_AGENT_SRC=/path/to/hermes-agent python tests/integration/host_delivery_check.py --json /tmp/nyx-host-delivery.json
python benchmarks/interaction_eval.py --json /tmp/nyx-interaction.json
```

**M2-05 受控语音验收**

7.37.0 的 [`nyx voice-check`](../voice-check.md) 在临时档案中通过真实语音入口重放固定问题，单独记录对照条件、目标命中、过期来源、无关注入和回答。支持外部转写与显式选择的本地 GGUF 模型。合成语音验证发现词面筛选在含误识别的输入上仍有取舍。下阶段应覆盖真实语音、混说、缺词、改口和不同说话人，不能根据受控结果推断通话采用率。

对支持的找物问句，语音预算分配前先检查物品线索。已入选的可信同来源更正仅在明确指向同一命名物品且时间严格较晚时才会排除旧位置。预算导致其他证据落选时，只剩一条的结果不建立追问焦点。原始记录和历史查询保留。

**主动跟进可行性验证**

当前 Nyx 在会话开始时提供待跟进事项。用户可以通过 `/nyx follow-ups` 查看，或用 `/nyx follow-ups off` 关闭。开启会话内跟进不表示同意后台通知。

- [Conduit Pulse](https://github.com/kaishi00/hermes-conduit/blob/b33a9699f5af1569c9b3182e2dc22dcacf0fb6ad/docs/FEATURE_MAP.md#L3403-L3429) 已支持用户启用的主动卡片。它有自己的记忆，[自动轮次通常绕过外部记忆提供方](https://github.com/kaishi00/hermes-conduit-notifier/blob/c5eef287e5a77bec90d1d1bb9434e2e809aeb3da/README.md#L3954-L3979)。开启前请核对读取范围，默认可能包含所有档案。
- 在具备[脚本预检查](https://github.com/NousResearch/hermes-agent/blob/dd426db4b4372b3b86bee20b4d8c693b5b7f3c16/cron/scheduler_pregate.py#L73-L100)的 Hermes 中，调度器可在调用模型前执行本地筛选。用临时档案和合成事件复测可运行以下命令。

```bash
HERMES_AGENT_SRC=/path/to/hermes-agent python -I tests/integration/host_followup_check.py
```

这次只验证六个判断。面试结束尚未获知结果时允许唤醒，新增独立事项也可以唤醒。无事、关闭、已进入冷却、事件取消时保持静默。脚本只返回布尔值，未注册任务、调用模型、投递消息或启动推送。

如果以后提供后台功能，建议由用户明确选择单一档案和已有的 [Bot Chat](https://github.com/kaishi00/hermes-conduit-notifier/blob/c5eef287e5a77bec90d1d1bb9434e2e809aeb3da/README.md#L222-L245)，默认关闭。按当地静默时段、每日上限、话题敏感性、用户忙闲与上次回应决定是否打扰。工具需在发送前重新确认用户意愿、当前档案、事件有效性和目标会话。已有冷却只代表上下文应用成功。后台通知应另行记录投递结果，未知时避免自动重发。Hermes 的预检查脚本报错或输出格式异常时可能继续调用模型，生产部署还需要独立的发送权限检查。

**M2-06 常规报告中的兴趣关联**

第一步采用[显式主题列表](../pulse-interests.md)。Nyx 仅在受信任的当前档案中按需只读查询。语言层识别明确兴趣或可能的撤回，来源、权限、时间和删除状态独立判断。Conduit notifier 在常规报告候选阶段用已有近期证据做关联。保留现有卡片、静默、去重和反馈机制，不向记忆提供方转交 Pulse 对话。

[可复现联调](../../tests/integration/pulse_interests_check.py) 使用临时档案和真实插件发现。设置 `HERMES_AGENT_SRC` 与 `CONDUIT_NOTIFIER_SRC` 指向兼容的源码后，运行 `python tests/integration/pulse_interests_check.py`。模型由记录输入的桩替代，不对外发送。后续验收单列候选、实际展示、有用反馈和打扰率。若需回退，先移除档案配置中的 `memory.pulse_topics`。没有新表或迁移。

**M2-06 离线验收与撤回顺序**

`nyx pulse-check` 以独立临时库验证主题和日期，另以同次读取中的已知兴趣验证接口可用。用户明确撤回后，晚导入的旧表述不能恢复该兴趣。排序限于按写入序号选取的最近 2,048 条记录，按原记录时间倒序，同一时刻按写入序号倒序。日期范围、配置许可、来源、删除和暂停规则仍独立生效。

[固定合成对照](../../benchmarks/results/m206_pulse_check_v1.json)在 7.38.1 源码中临时放入同一 `pulse_check.py`，对两版分别运行 `_isolated()`。样例围绕已知误判设计。它能检验回归，无法估算线上精度。配套插件联调用固定模型回复验证重复候选、静音规则和撤回，未向设备投递。

[实际反馈评分](../pulse-interests.md#评估实际反馈)单独接受去标识的标注，按是否使用线索分别汇总。未观察到的展示与反馈保持未知，不以模型生成或候选入选代替展示。没有新增遥测，真机展示与长期反馈仍需获授权的独立验收。
