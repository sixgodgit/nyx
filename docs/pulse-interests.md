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
