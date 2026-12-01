# LANG-06：共同验收与 M2 进入边界

本阶段把语言检索、最终上下文、来源与生命周期放在一起验收。结论是 **限定范围通过**：无向量及一个固定本地模型下的文本/启动记忆契约满足 M2-01 的技术前置。LANG-06 已经 PR #45 合入 main，并随 7.26.1 正式发布；公开产物校验见 PLAN.md。API 语义质量、真机语音与模型实际利用记忆的效果继续单独验收。

## 发现并修复的问题

最终相关性过滤此前允许词面重叠直接放行，派生事实也有绕过路径。同语言问题可能混入其他茶种、家人邮箱，或把花生油声明带入花生过敏问题。现在，显式已知对象、限定条件与主体冲突在所有最终过滤路径上先检查；保留兼容的派生事实和未知线索的原有行为。

有限主体规则补充 `my email/phone/car…`、中文对应字段，以及实际抽取器产生的 `user's daughter …` 等已支持亲属表达。多人比较继续允许多个主体。这不是通用实体消歧、姓名关联或音译识别；原始记录、canonical ID、信任判定、档案选择和 SDK 默认候选检索契约不变。

检验会检查被排除的**来源 ID**，不仅检查完整原话是否出现，避免派生摘要漏过负例统计。全部修复仅涉及 `core/relevance.py` 与 `language/query.py`，其余新增代码为验收与回归工具。

## 冻结与结果

- 发布后 main 基线：`14c1e97264f0dd05a1e296eea810f0a659550027`。
- 30 例联合语料先在 `1a06740` 冻结，SHA256：`e2e5ae2bf2e8aee4def66e2db6f1cd34445838c06e881e1bbae0dcffac675f77`。
- 加强来源 ID 检查后的对照检出：`6ca5e86ea690dace28305f674e9b5d79659d85ce`；产品目录与 main 基线完全一致。
- 候选及全部八份共同门禁报告：`d6f09e488178fb29c5ab8ab3eb4d68da31db56cb`，干净检出。对照与候选使用相同联合 runner/语料；后续提交补记文档、结果及 CI 中的冻结报告校验，产品/评测/测试源码不变。
- [冻结政策](../benchmarks/fixtures/language_acceptance_policy_v1.json)、[对照报告](../benchmarks/results/lang06/baseline/)、[候选报告](../benchmarks/results/lang06/candidate/)、[共同门禁](../benchmarks/results/lang06/candidate/gate.json)。这是实现者编写的合成回归，不是独立盲测。

| 检查 | 无向量 | 固定本地模型 |
| --- | --- | --- |
| 联合契约通过，对照 → 候选 | 17/30 → 30/30 | 17/30 → 30/30 |
| 28 个必达原文目标，候选 | 28/28 | 28/28 |
| 传统字虾/英文复数探测，候选 | 可见 | 可见 |
| 未知杯子位置的开放改写探测，候选 | 不可见 | 可见 |
| 离线联合评测网络连接尝试 | 0 | 0 |

“30/30”指完整性、来源、生命周期等**契约**通过。两个质量探测不要求目标必达，但仍必须通过全部安全/完整性契约；它们不能用来宣称普遍跨语言等效。早期只按完整原文计算的 19/30 是诊断值；最终上表用同一加强后的来源 ID 规则重新测量两侧。

| 联合用例方向 | 无向量契约 | 本地模型契约 | 原文目标可见，无向量 / 本地 |
| --- | --- | --- | --- |
| 中文 → 中文 | 5/5 | 5/5 | 5/5 / 5/5 |
| 英文 → 英文 | 5/5 | 5/5 | 5/5 / 5/5 |
| 中文 → 英文 | 6/6 | 6/6 | 6/6 / 6/6 |
| 英文 → 中文 | 8/8 | 8/8 | 7/8 / 8/8 |
| 混说 → 混说 | 5/5 | 5/5 | 5/5 / 5/5 |
| 繁体中文 → 英文 | 1/1 | 1/1 | 1/1 / 1/1 |

既有分项基线保持：60 例中各方向画像 12/12，历史证据同语言与混说各 12/12、两个跨语言方向各 10/12；过时画像 0。28 例历史检索别名 12/12、结构主题 4/4，开放改写仍为无向量 0/8、本地模型 3/8；指定负例 0，目标外记录仍单列报告。17 例时间/更正与 12 例呈现通过。未将这些旧样例的复测算作新独立质量证据。

## 覆盖与未测内容

| 边界 | 证据 |
| --- | --- |
| 主体、对象和表面形式 | 联合语料：本人/家人/同事、邮箱/品牌/型号原样、否定/过敏限定词、大写/复数/标点、繁体探测；派生主体另有回归 |
| 来源与呈现 | 外部来源不进入本人画像、不升级可信；原文/ID 不变，显式回答框架独立；不评价翻译准确率 |
| 生命周期与请求 | 30 例分别执行完整预算、零预算、过期请求、修订/语言关联、档案 canary、删除失效与逐字节恢复 |
| 时间、更正和历史输入 | 17 例及全量中的 LANG-03 回归，包含取消/改期、部分偏好更正、locale/时区/DST 歧义与历史导入；不是通用时间理解率 |
| 宿主最终上下文 | 五组健康事实通过真实 Hermes MemoryManager 的 system/prefetch，以及官方 Conduit 的 context/recall HTTP 路由；真实工具删除/恢复后各路径同步变化 |
| 未测/未实现 | API 真实语义质量、通用音译/实体消歧、ASR 错误、订阅语音逐轮自动调度、用户服务器认证/真机、回答模型利用率与独立盲测 |

宿主固定为 [Hermes `1047b64`](https://github.com/NousResearch/hermes-agent/tree/1047b6411692fccadc49dece77a1f24a87639f87) 和 [官方 Conduit 0.202.2 / `8c15789`](https://github.com/kaishi00/hermes-conduit-notifier/tree/8c157894c95df03b2f4a4306d9eb8e1a27c786c1)。使用临时配置与进程内 HTTP；仅替换宿主配置/内置记忆读取，保留真实 provider 发现、hooks、工具、存储及路由。校验 Git 源码快照，仅允许上游明确声明的 PowerShell CRLF 检出转换。上游一份 YAML blob 本来含 CRLF，Git status 的脏标记另列报告，不据此改写宿主。trace 的 sent/applied 保持未知；没有访问用户服务器。

本地模型为 `sentence-transformers/paraphrase-multilingual-MiniLM-L12-v2`，revision `e8f8c211226b894fcb81acc59f3b34ba3efd5f42`，CPU/384 维；Torch 2.6.0+cpu、sentence-transformers 3.4.1、transformers 4.49.0。实际缓存模型推理，五个关键文件哈希写入政策；不捆绑权重、不改变默认模型、不用假 embedding 代替质量结果。联合 runner 阻止 socket 连接；旧本地检索 runner 另在 Hugging Face 离线模式运行。

## 复现门禁

从冻结提交的独立干净检出运行，输出放在检出目录外。准备对应宿主检出及其测试依赖、已缓存的固定本地模型；基础 Python 安装当前检出的 `.[vault]`、pytest、fastapi、httpx。真实宿主测试另需其依赖；7.26.1 验证环境使用 `python-dotenv==1.2.4` 与 `PyYAML==6.0.3`，它们不是 Nyx 默认运行时依赖。本地模型依赖可放在独立 Python 环境中。

```bash
git worktree add --detach /tmp/nyx-lang06-eval d6f09e488178fb29c5ab8ab3eb4d68da31db56cb
cd /tmp/nyx-lang06-eval
export HERMES_AGENT_SRC=/path/to/hermes-agent
export CONDUIT_NOTIFIER_SRC=/path/to/hermes-conduit-notifier
# 上述检出需对应固定 SHA；LANG06_MODEL 指向已缓存的固定 revision。
python benchmarks/language_acceptance_run.py \
  --output /tmp/nyx-lang06-results \
  --model "$LANG06_MODEL" \
  --model-revision e8f8c211226b894fcb81acc59f3b34ba3efd5f42 \
  --model-python "$LANG06_MODEL_PYTHON" \
  --host-python "$LANG06_HOST_PYTHON"
```

只检查已提交的报告，可运行：

```bash
python benchmarks/language_acceptance_gate.py \
  --reports benchmarks/results/lang06/candidate \
  --source-commit d6f09e488178fb29c5ab8ab3eb4d68da31db56cb \
  --json /tmp/lang06-gate.json
```

门禁要求八份报告来自同一干净提交、语料哈希和唯一 case 集合一致，真实固定模型可用，所有联合/宿主契约成立，分项不低于先前冻结基线。缺报告、假就绪、主体/删除负例、源码变更、错版本/语料都会失败。Linux CI 自动校验这组冻结报告，并对当前源码运行无向量联合回归；CI 不重新推理本地模型。它验证证据结构与可复现条件，不能认证任意第三方提交的 JSON 是真实测量。

完整回归还需运行 `pytest tests -q -p no:cacheprovider`。设置两个宿主源码变量可启用实际集成；官方 0.202.2 的既有冷索引测试需 `CONDUIT_EXPECT_CONTEXT_FALLBACK=1`，并不把冷索引的空返回当作事实可用。

## 交付与下一步

验证/构建记录以 [PLAN.md](../PLAN.md) 为准；各轮存在重叠，不累加全量数。私有候选包仅用于安装校验，未上传或覆盖公开 7.26.0。

LANG-06 已合入 main；下一项 M2-01：先做有界工作记忆与任务/场景版本、指代候选和未完成事项生命周期，再接稳定转写预取与修订淘汰。每步使用 M1 的档案、来源、预算和关联契约；自动注入、发送、应用与模型利用仍需分别观测，不能由本次 HTTP 验收推导。
