# M2-05 交互评测

用带有独立标注的最终上下文记录，分别核算发送、应用及回答采用情况。只有能确认的样本才进入对应指标的分母。例如，客户端明确报告入队，随后断线，发送、应用和采用都保留为未知。

想直接测试真实 Nyx 检索和可选本地模型，可运行 [`nyx voice-check`](voice-check.md)。以下命令使用预先标好的样例，只检查评分公式。

```bash
python benchmarks/interaction_eval.py
```

[九轮合成样例](../benchmarks/fixtures/m205_interactions_v1.json)包含中英文双向和混合表达、钥匙位置更正、转写错误、重复打扰、预约取消和缺失回执。所有预期事实、回执、采用情况和时间都由样例给定，特意包含错误结果。它们用于复查评分公式。真实召回、模型回答、音频识别和设备延迟仍需独立测量。

## 采集与输入

请在可信宿主中，按同一套模型、工具、预算与数据版本分批评测。每批只使用同一档案、同一宿主和一个最终通道。每轮保留一次定稿记录。收到回执时，用请求编号和返回内容的摘要核对原请求，避免把后一轮的结果关联到旧转写。保留未送达和未评估的轮次。中间候选、同一请求的重试和被替代的修订不单独计分。

从 `provider.context_trace(channel)` 取对应最终输出的副本，使用独立评审和宿主事件补齐标签。将下列 JSON 数组作为输入。示例用局部代号代替原始编号。

```json
[
  {
    "trace": {
      "request_id": "r1",
      "evidence_ids": ["m2"],
      "queued": null,
      "sent": true,
      "applied": true,
      "model_used": true,
      "used_evidence_ids": ["m2"]
    },
    "required_ids": ["m2"],
    "relevant_ids": ["m2"],
    "stale_ids": ["m1"],
    "late": false,
    "latency_ms": 210,
    "followup_asked": false,
    "disruptive": null,
    "asr_error": null
  }
]
```

- 先依据原始事实、有效期和任务确定三组标签。每轮都要提供 `required_ids`、`relevant_ids`、`stale_ids`，空数组代表明确没有此类证据。必需项应包含在相关项内。过期且不应沿用的事实与相关项不重合。用户主动询问过去时，按问题的时间范围判断。
- `trace.request_id` 必须唯一，`trace.evidence_ids` 只包含最终选入的证据编号。如果还传入会话和轮次编号，同一通道的同一会话和轮次只能出现一次。没有可用轮次编号时，采集方需先完成跨请求去重。
- 逐轮语音上下文没有选入证据时，即使状态为 `partial` 也不能确认入队或发送。只有确认整段上下文已发送且实际应用，才可标为 `applied=true`。只有评审了回答与原始证据的对应关系，才可填写 `model_used` 和 `used_evidence_ids`。确认没有采用时填 `false` 和 `[]`。采用范围限于这段上下文中的证据。回答恰好提到相同词语不能证明来源，无法归因时两项均留空。
- `late` 由宿主按预先约定的本轮应用期限及轮次切换判定。`latency_ms` 用同一单调时钟测量，从定稿开始到宿主确认应用为止。只有应用成功的轮次可填写这两项。
- `followup_asked` 表示助手实际发出了主动跟进。`disruptive` 只标注已发出的跟进，依据用户反馈或独立评审判断是否打扰。`asr_error` 以独立核对的转写为准，每轮一个布尔值。无音频、无评审时保留未知。
- 所有观察项均允许省略或填 `null`。请用本批次内一致的临时代号替换编号，保留独立的标注依据。原始音频、凭证、转写、回答及整份追踪日志都无需写入样本。输入留在本地受限目录，避免提交到仓库。

```bash
python benchmarks/interaction_eval.py --input /path/to/turns.json --json /path/to/report.json
```

## 读懂结果

报告只输出汇总计数、比例、时延和输入类型。`source=synthetic` 表示使用内置样例。`supplied_labels` 仅说明外部提供了数据，真实性由采集方负责。

每项比例为 `positive / observed`，同时列出适用范围内缺失的 `unknown`。分母为零时比例是 `null`。比较两次评测前，先核对覆盖数量。少量已确认回答无法代表整批交互。

| 指标 | 适用范围与正例 |
| --- | --- |
| `turns` | 输入中已生成最终记录的轮数。未生成记录的请求需另行统计 |
| `queued`、`sent`、`applied`、`model_used` | 各自有明确观察的轮次中，对应阶段为真的比例 |
| `required_visible` | 有必需项且应用状态已知的轮次中，已应用且所有必需项均入选的比例。时机另计 |
| `required_used` | 有必需项且已评审的轮次中，回答采用了全部必需项的比例 |
| `stale_use` | 有过期项且已评审的轮次中，回答采用了任一过期项的比例 |
| `unrelated_injection` | 应用状态已知的轮次中，已应用且夹带了相关项以外证据的比例 |
| `late_application`、`latency_ms` | 已应用且有对应时间标注的轮次。统计迟到比例，以及按升序向上取整排名的 P50 和 P95 毫秒值 |
| `followup_asked`、`disruptive_followup` | 前者统计观察到主动跟进的比例。后者在确实发出并评审过的跟进中统计打扰比例 |
| `asr_error` | 已核对转写的轮次中，存在识别错误的比例。计量单位是轮次 |
