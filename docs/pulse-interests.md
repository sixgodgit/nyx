# Interest hints for Conduit Pulse

[中文](#中文)

Nyx 7.38.0 adds an optional provider method. A compatible Conduit notifier must call it. Updating Nyx alone leaves Pulse unchanged.

Suppose you said “I like robotics” last week. Today you mention an open day at a robotics lab. Pulse can weigh that connection in its next regular report. It may still decide to say nothing. This feature adds no model call, scheduled task or separate notification.

## Enable on one private profile

1. Use a single-person Hermes profile with Nyx as its active memory provider. Confirm the profile's existing `nyx.json` explicitly names the correct absolute `data_dir`. If it is missing, verify the live store path first. A shared store can contain statements from another profile. Use a dedicated store for this feature.
2. In Conduit, turn on Pulse and its memory. Limit report reading to **this profile** (`report_profiles` set to `this`). A report reading all profiles is ineligible even if there is only one.
3. In that profile's `config.yaml`, merge the topic list into the existing memory section. Keep its other settings intact.

```yaml
memory:
  provider: nyx
  pulse_topics:
    - robotics
    - 具身智能
```

Choose 1–12 short, non-sensitive labels of 2–48 characters each. Use letters, numbers, spaces or simple punctuation. The match handles case and character width. It does not translate topics or expand synonyms. Restart Hermes after changing plugins. Remove `pulse_topics` to stop future hints. Pausing Nyx or turning off Nyx follow-ups also blocks them. These controls do not retract past reports.

## What crosses the boundary

The trusted host calls `pulse_interests(hermes_home=..., topics=...)` with the active profile and configured labels. No Pulse chat lines or prompts are sent to the provider. Nyx reads the local database without initializing a session or running maintenance. It returns matching labels in the configured spelling and the dates of the statements. For example, the result might be `({"topic": "robotics", "date": "2026-12-20"},)`.

Only explicit, standalone first-person statements in supported Chinese or English forms qualify, from a previous calendar day within 365 days and the latest 2,048 records. Messages longer than 512 characters, deleted entries, sensitive records and entries without trusted user provenance are ineligible. A recognized later retraction suppresses older evidence. Wording and time limits mean the match can miss a change of mind. Remove a label to exclude it reliably.

The notifier may add at most one hint to the regular report's existing candidate prompt when it has corresponding recent evidence in this profile. The Pulse model provider can see the label and date alongside the report's usual inputs. The host still decides whether to show a card. The method is for a trusted host, with no tool or HTTP endpoint. It never searches the vault.

## Offline checks

Run `nyx pulse-check` with Nyx 7.39.0 or later. It starts an isolated process and calls the real provider against 22 synthetic histories in temporary stores. Each history has an independent positive control. A missing control makes the run fail, so an unavailable provider cannot earn credit for silence. The check does not read your conversations or tell you whether Conduit is installed.

Look for 10 exact topic and date matches, 12 silent cases and no failed cases. The newest statement in the bounded window wins by recorded time. Write order breaks ties. The test covers late imports, a change of mind, emphasis, quoted examples and unrelated words. Model choice, display and feedback stay unknown in this replay.

### Score separate observations

Nyx does not automatically collect feedback. To score a previously labeled set, run the following command from a checkout with the [six synthetic example rows](../benchmarks/fixtures/m206_pulse_outcomes_v1.json), or substitute a local file you prepared.

```bash
nyx pulse-check --outcomes benchmarks/fixtures/m206_pulse_outcomes_v1.json
```

Use a UTF-8 JSON array up to 1 MiB. Include one row per regular report, counting retries once. Use a single private profile per batch. Choose one potential connection per report before labeling outcomes, including reports that stayed silent. Never include chat text, real IDs, topics or secrets.

| Field | What to record |
| --- | --- |
| `report_id` | Unique local string such as `r1`. Omitted from output. |
| `hint` | Whether the final candidate prompt contained the hint. Must be `true` or `false`. |
| `candidate` | Whether the model proposed the connection before filtering. A candidate can exist without a hint. |
| `shown` | Whether the user was shown the corresponding card. A candidate, selection or queued push alone cannot confirm display. |
| `helpful` | Explicit feedback about usefulness, only for a confirmed display. |
| `disruptive` | Explicit feedback about interruption, only for a confirmed display. A useful card can still arrive at a bad time. |

Use `true`, `false` or `null` for the last four fields. Silence from the user leaves both feedback fields unknown. Scores separate reports with and without a hint. Each rate is yes divided by known observations for that metric. A missing denominator gives `null`. These groups are descriptive and cannot establish causation.

The command exits with 0 for a passing synthetic replay or valid input, 1 for a replay failure and 2 for invalid input. It never writes the supplied reports to Nyx.

## 中文

Nyx 7.38.0 提供可选的兴趣查询接口，需要支持它的 Conduit notifier。只升级 Nyx 不会启用后台分享。

比如上周你说过“我对具身智能感兴趣”，今天提到“具身智能实验室开放参观了”。下次出常规报告时，Pulse 可以结合两件事判断是否值得提醒你。它也可以保持沉默。没有额外的模型调用、定时任务或单独推送。

### 启用和关闭

1. 在单人 Hermes 档案中使用 Nyx。确认该档案 `nyx.json` 的 `data_dir` 已明确指向正在使用的专用记忆库绝对路径。共用库可能包含其他档案的发言。如果路径缺失，先核实已有库的位置，避免切到空库。
2. 打开 Conduit 的 Pulse 和 Pulse 记忆。报告阅读范围选择**仅当前档案**（`report_profiles` 为 `this`）。即使只有一个档案，选择“全部”也不会触发。
3. 把上方 YAML 示例中的 `pulse_topics` 合并到当前档案 `config.yaml` 已有的 `memory` 下，保留其余设置。升级插件后重启 Hermes。可选 1 至 12 个非敏感主题，每项 2 至 48 个字符。支持大小写和全半角归一化，不自动翻译或扩展近义词。
4. 删除 `pulse_topics` 即可停止后续分享。`/nyx pause` 和 `/nyx follow-ups off` 也会阻止新提示，已经生成的报告会保留。

### 隐私和限制

插件只把当前档案路径和配置里的主题列表交给 Nyx。Nyx 以只读方式检查最近 2,048 条记录，查找过去 365 天内、今天之前、长度不超过 512 字符的中英文第一人称明确表述。仅接受写入时已绑定可信用户来源的记录，过滤已删除和敏感内容，不查询保险箱。识别到后续撤回时会抑制旧兴趣。规则可能漏掉委婉表达或超出窗口的更正，若希望彻底排除某个主题，请从配置中移除它。

Pulse 报告已有近期依据时，最多采用一条提示。Pulse 所用模型可以看到配置中的主题名和历史日期，以及原本就会收到的报告输入。Nyx 不会传出历史原文、记忆编号或保险箱内容。接口仅供受信任的宿主使用，没有新增聊天工具或 HTTP 接口。


### 离线验收

安装 7.39.0 后运行 `nyx pulse-check`。它在隔离进程中使用临时记忆库，调用真实 Nyx 提供方。每个场景都会额外验证一条确定能召回的对照兴趣，避免把接口故障算成正确沉默。预期应提示的 10 条主题和日期完全匹配，另 12 条不产生目标提示。记录时间决定先后，同一时间按写入顺序判断。该命令不检查手机和插件安装状态，也不会读取个人会话、调用模型或发送通知。

### 评估实际反馈

Nyx 不会自动采集反馈。可在仓库中运行下列命令检查[六条合成样例](../benchmarks/fixtures/m206_pulse_outcomes_v1.json)，也可以替换成独立标注的本地文件。

```bash
nyx pulse-check --outcomes benchmarks/fixtures/m206_pulse_outcomes_v1.json
```

文件为不超过 1 MiB 的 UTF-8 JSON 数组。同一批使用一个档案，每份常规报告只记一次，保留没有提醒的报告。事先选定每份报告要评估的一个关联，重试不重复计数。只填以下六个字段，勿放入聊天内容、主题、真实编号或密钥。

| 字段 | 标注依据 |
| --- | --- |
| `report_id` | 本批唯一的临时代号，例如 `r1`，不会出现在汇总中 |
| `hint` | 最终候选提示中是否含这条旧兴趣线索，必须是 `true` 或 `false` |
| `candidate` | 过滤前模型是否生成对应候选，无提示也可以有候选 |
| `shown` | 是否确认向用户展示了对应卡片，仅入选或排入推送队列不足以确认 |
| `helpful` | 用户是否明确反馈有用，仅统计确认展示的卡片 |
| `disruptive` | 用户是否明确反馈被打扰，仅统计确认展示的卡片。有用的提醒也可能时机不对 |

后四项使用 `true`、`false` 或 `null`。未确认展示时两个反馈字段必须为 `null`。没有回应时也保留未知。命令按是否有线索分组，每项比率用肯定数除以该项已知数，没有已知样本时为 `null`。例如样例中有线索的两次展示，只有一次明确反馈有用，另一条为未知，因此应同时查看分母。分组统计不能证明因果关系。输入不会写入记忆库。

自检通过或标注文件有效时退出码为 0，回放失败为 1，输入无效为 2。
