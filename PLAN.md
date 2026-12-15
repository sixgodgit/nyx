**Nyx 执行计划与进度**

更新日期：2026-12-15。设计基线：v7.24.1 / `4f05ddbf9860517fbd7f84cd2c15aa70bfcc13e6`。

本文件是仓库内的执行进度入口，供当前及后续 Codex 工作续接；不代表已写入 Codex 原生任务面板。每个阶段的实施方案、验收与回退要求见对应文档。状态按证据更新，不以推测的百分比表示完成度。

**当前优先顺序**

1. M1 已发布 v7.25.0；继续保留现有接口和用户数据。
2. 7.26.1 已正式发布到 GitHub 与 PyPI，包含 LANG-06 修复与限定范围共同验收；LANG-00 至 LANG-05 与 Windows 修复已随此前 7.26.0 发布。
3. M2-01 已实现显式工作记忆接口并接入 Hermes 相邻轮次预取。Nyx、Conduit 和 notifier 的通话身份及转写修订接入已合入各自主线。下一项是在真机上测量迟到率和模型实际采用率。
4. 随后依次推进 M3 动态世界、M4 经验闭环、M5 多设备与生态。

其他阶段目前只做方案。不得把已有文件骨架、接口成功或相关模块存在当作整个阶段完成，也不把计划当作推送、部署或发布授权。

**里程碑总览**

| 工作流 | 当前进度 | 下一项 | 进入条件 | 方案 |
| --- | --- | --- | --- | --- |
| M1 内核收敛 | M1-01 至 M1-06 已验收并发布 v7.25.0 | M2-01；实际语音部署另待连通验证 | 保留现有数据与接口，逐路径验收 | [M1 方案](docs/plans/m1-core.md) |
| LANG 语言解耦 | LANG-00 至 LANG-05 已发布；LANG-06 限定范围验收通过并合入 main，已随 7.26.1 发布 | M2-01 | [共同门禁与未测边界](docs/language-acceptance.md) | [语言方案](docs/plans/language-decoupling.md) |
| M2 连续交互 | 7.27.0 包含工作记忆内核和 GPT-Live 通话内相邻轮次续接 | 真机验证挂断、重连、迟到与模型实际采用 | M1 + LANG 技术前置限定范围通过；真机验收另行执行 | [M2 方案](docs/plans/m2-continuous-interaction.md)、[语音接入调查](docs/plans/m2-voice-memory.md) |
| M3 动态世界 | 已规划，未开发 | 固定一个动态找物任务 | M1 + LANG + M2 任务上下文稳定 | [M3 方案](docs/plans/m3-world-state.md) |
| M4 经验闭环 | 已规划，未开发 | 任务经历、动作与结果契约 | M3 可记录可信状态变化 | [M4 方案](docs/plans/m4-experience.md) |
| M5 多设备与生态 | 已规划，未开发 | 真实设备需求与一致性边界 | 核心稳定且存在跨设备需求 | [M5 方案](docs/plans/m5-ecosystem.md) |

完整目标架构：[架构基线](docs/plans/architecture.md)。方案索引：[docs/plans](docs/plans/README.md)。

**M1 子任务**

| ID | 交付 | 状态 | 依赖 / 验收证据 |
| --- | --- | --- | --- |
| M1-01 | RecallRequest / EvidenceRef / ContextPacket、结构化入口及安全导出 | 验证完成；已随 7.25.0 发布 | [接口与边界](docs/recall-contracts.md)；43 项契约测试、真实写入/遗忘/恢复流程；全量结果见下方证据说明 |
| M1-02 | 统一最终上下文预算与证据完整性 | 验证完成；已随 7.25.0 发布 | [共享编排说明](docs/context-composition.md)；MemoryBundle 与逐轮打包助手已采用；宿主配额收敛见 M1-03 |
| M1-03 | Nyx 可控的 Hermes / MCP 适配器接入契约与真实 trace | 本地实现与真实宿主模块集成验证完成；实际服务器/真机未验证；已随 7.25.0 发布 | [适配器与边界](docs/host-context.md)；共同预算、完整证据、无正文 trace；真实 Hermes 与官方/分叉 Conduit HTTP 检查通过，发送/应用状态仍未知 |
| M1-04 | 显式 StoreContext 与档案隔离 | 核心闭环验收完成；已发布 | [实现范围与降级边界](docs/store-context.md)；真实双档案并发、线程池、历史导入、配置/凭证、删除恢复已验证 |
| M1-05 | 持久投影任务、就绪水位与事务账本迁移决策 | 画像/待跟进验收完成；已发布 | [权威及恢复决策](docs/projection-readiness.md)；批次/水位同事务、租约隔离、真实进程中断、旧记录恢复与来源变更失效已验证；权威未迁移 |
| M1-06 | 兼容性、故障注入与交付门禁 | 本地与四版本 CI、构建/发布门禁通过 | Python 3.12/3.13 各 1203 通过、2 跳过；真实 Hermes 与官方 Conduit HTTP 集成另行通过；构建/CI/发布独立记录 |

**LANG 子任务**

| ID | 交付 | 状态 | 依赖 / 验收要求 |
| --- | --- | --- | --- |
| LANG-00 | 中英文及混合输入的冻结基线与留出数据 | 已冻结并完成前后对照 | [60 个合成样例](docs/language-adapters.md)，按人物/事件分组；冻结提交 `134f7c1`，画像与历史检索单独计量；不是独立盲测质量证明 |
| LANG-01 | 输入语言、回复偏好、locale、timezone 的独立契约 | 实现与验证完成，已随 M1 兼容发布 | [LanguageContext](docs/language-context.md)；53 项专项测试纳入全量；缺省导出兼容，输入/回复偏好独立，元数据不充当授权 |
| LANG-02 | 语言适配层、稳定语义键及实体别名 | 验收完成并经 PR #41 合入 main；已随 7.26.0 发布 | [适配器及边界](docs/language-adapters.md)；41 项新增测试纳入全量；已知精确别名关联、旧标签兼容，保留原话/ID/来源及带条件健康声明 |
| LANG-03 | 中英文时间、否定、取消及跨语言更正 | 本地与四版本 CI 验收完成并经 PR #41 合入 main；已随 7.26.0 发布 | [时间与更正政策](docs/language-time.md)；原时间框架回放、明确歧义、否定输出、唯一事件关联与导入/删除恢复 |
| LANG-04 | 词法与可选跨语言语义召回的融合 | 本地及四版本 CI 验收完成并经 PR #41 合入 main；已随 7.26.0 发布 | [召回政策与实测](docs/language-recall.md)；有界精确别名、类型冲突约束、真实本地模型及未测 API 分开记录 |
| LANG-05 | 原文、结构化事实与呈现语言分离 | 本地及四版本 CI 验收完成并经 PR #41 合入 main；已随 7.26.0 发布 | [呈现分离与限制](docs/language-presentation.md)；默认兼容、引用绑定、共享预算、来源/事实字段不改、配置独立 |
| LANG-06 | 中英四向、混说及宿主最终上下文验收 | 限定范围通过并合入 main；已随 7.26.1 发布 | [30 例联合、真实模型与五组宿主门禁](docs/language-acceptance.md)；不含 API/ASR/真机/模型利用率 |

**M2–M5 子任务**

| ID | 交付 | 状态 | 关键验收 |
| --- | --- | --- | --- |
| M2-01 | 有界工作记忆与任务状态 | 7.27.0 包含工作记忆内核、回放及 Hermes 单焦点续接 | 指代、任务切换、未完成事项均有作用域与版本 |
| M2-02 | 稳定转写预取与宿主能力协商 | 手机 GPT-Live 自动召回已发布；有界提供方与可选通话协议已完成三端本地联调并合入主线 | 真机注入时机、模型采用及跨厂商验收待完成 |
| M2-03 | 最新轮次/修订管理、失效与迟到结果淘汰 | GPT-Live 已实现按通话及修订淘汰并纳入 7.27.0；真机与其他宿主待验收 | 场景回放中无跨轮误注入；这是 M1 关联字段之上的新调度能力 |
| M2-04 | 幂等写入与通话结束归档对账 | 待前置验收 | 转写修订、断线重连、重试和归档不会重复晋升 |
| M2-05 | 应用确认、主动跟进与长期交互评测 | 待前置验收 | 分开报告生成、发送、应用和模型利用；跟进有去重与冷却 |
| M3-01 | 动态找物任务与固定对照基线 | 待前置验收 | 固定感知、规划、工具与成本预算 |
| M3-02 | 实体身份、空间参照与状态投影 | 待前置验收 | 明确身份关联、坐标版本和来源证据 |
| M3-03 | 新鲜度、不确定性、冲突与重新观察 | 待前置验收 | 区分最后见到、目前确认、推测和未知 |
| M3-04 | 仿真回放与具身任务验收 | 待前置验收 | 减少搜索成本，且不增加无依据的确定判断 |
| M4-01 | Episode / ActionAttempt / Outcome 契约 | 待前置验收 | 动作报告与结果观测可分别追溯 |
| M4-02 | 经验候选、适用条件与失败归因 | 待前置验收 | 区分感知、记忆、规划和执行失败 |
| M4-03 | 巩固验证、激活、撤销与依赖遗忘 | 待前置验收 | 提案不冒充已生效经验，删除传播到派生物 |
| M4-04 | 留出任务与消融验收 | 待前置验收 | 改善任务结果，收益不依赖提高预算或泄漏答案 |
| M5-01 | 设备身份、共享作用域与需求验证 | 待前置验收 | 明确谁能访问哪些记忆 |
| M5-02 | 可选 daemon / SDK / 能力协议 | 待前置验收 | 单机直接调用继续可用，核心保持精简 |
| M5-03 | 同步、离线、删除失效与冲突处理 | 待前置验收 | 不把已发送远端内容宣称为可完全撤回 |
| M5-04 | 跨宿主兼容矩阵与逐步发布 | 待前置验收 | 真实设备端到端验证及可恢复升级 |

**验证与发布记录**

M1-01 的已有证据，日期 2026-11-20：

- Python 3.12 全量：1,037 通过、2 跳过；启用真实 Hermes 源码集成。此轮包含 43 项新契约测试。
- 全量之后新增的真实公开 API 写入 → 召回 → 遗忘 → 恢复测试：1 项通过。
- Python 3.13 专项：44 项通过，包含契约测试与另外启用的 Conduit HTTP 集成。
- 构建及干净环境安装验证通过。各轮测试有重叠，不能相加为新的“全量通过数”。

已发布的 v7.24.1 不包含本地 M1 改动。既有语音启动接口已发布，但用户实际服务器部署及真机逐轮召回尚未据此验证。后续发布必须更新所有关联版本并独立记录；不得使用本地验证 wheel 覆盖同版本公开包。

M1-02 的已有证据，日期 2026-11-22：

- Python 3.12 全量：1,107 通过、2 跳过；启用真实 Hermes 源码集成。新增 29 项编排器测试与 40 项集成测试均包含在此轮全量中。
- Python 3.13 专项：71 项通过，包含上述新增测试、真实公开 API 写入/遗忘/恢复流程，以及另行启用的 Conduit HTTP 集成。
- 既有 8 个个人故事、48 个问题回放：事实可见率 0.95、问题证据完整率 0.94、每问无关记录 1.58、平均注入字符 184.12，与已记录的小样例基线一致；这不是新的留出集或语言等效结论。
- 证据保持完整输入单元；上游画像/待跟进提取及 MCP 既有截取仍需 M1-03 协调。当前不宣称跨 system/prefetch 调用已具有共同宿主配额。

M1-03 的已有证据，日期 2026-11-22：

- Python 3.12 全量：1,123 通过、2 跳过；启用真实 Hermes 源码集成，其中包含 16 项新增宿主测试。保留既有 Starlette/httpx 弃用提醒。
- Python 3.13 专项：162 通过，覆盖契约、共享预算、Hermes/MCP 适配、真实写入/遗忘/恢复及官方 Conduit 0.194.5 的真实 HTTP 集成。既有分叉另行验证 1 项通过；测试存在重叠，不相加成全量数。
- 既有 8 个个人故事、48 个问题回放：事实可见率 0.95、问题证据完整率 0.94、每问无关记录 1.58、平均逐轮注入 184.12 字符，与 M1-02 基线一致。常驻块平均 797.25 字符，原为 783；来源类别的逐项标记增加少量开销。这是复用回归样例，不是新留出集或语言等效证明。
- wheel 构建、离线干净环境安装与共享渲染导入检查通过。打包版本仍为本地验证用 7.24.1，不得覆盖同版本公开包。
- 官方插件从 0.185.0 已支持 Nyx 开场记忆。当前订阅 GPT-Live 源码支持开场 briefing 与 Hermes 委派，但没有独立 `recall_memory` 工具，也不保证逐句自动检索。已验证开场事实和额外历史查询的 HTTP 路径；真机通话和用户实际部署仍待验证。
- 当前云环境内外 SSH 检查均在认证前被拒绝；未访问、更新或重启用户服务器。`context_trace` 仅证明已生成，发送与应用明确记为未知；完整实现、预算范围和外部截取边界见 [适配器说明](docs/host-context.md)。

**Git 分支与续接方式**

M1 实现分支 `codex/m1-core` 已经 PR #40 合并到 `main`，保留并完成此前成果，加入 M1-04/05、验收与 LANG-01 元数据。原 `work` 和 M1 分支保留。语言分支 `codex/language-decoupling` 从 `d78016d634e98231cfda31ea4051b39000b5a337` 创建，LANG-00/02/03/04/05 已经 [PR #41](https://github.com/sixgodgit/nyx/pull/41) 合入主分支，合并提交 `857e3d8fe7d228e4b1519828c66572dc597446c6`；LANG-00 至 LANG-05 已随 7.26.0 发布。以下各批交付记录保留当时的验证与发布状态，当前状态以本段及上方任务表为准。本轮 issue #39 使用从该主分支基线创建的独立工作树 `/workspace/nyx-issue39`、分支 `codex/fix-39-windows-forget`，见 [PR #42](https://github.com/sixgodgit/nyx/pull/42)；未重做或撤销既有语言功能。

| 工作流 | 计划分支名 | 创建基线 / 规则 |
| --- | --- | --- |
| M1 | `codex/m1-core` | 执行时从保留当前 M1 改动的可审阅基线继续；先记录并保护已有工作 |
| LANG | `codex/language-decoupling` | 已从 `d78016d` 创建；冻结基线 `134f7c1`，适配器产品代码 `96654ff`；当前累积 LANG-00/02/03/04/05，完整语言工作流仍在继续 |
| M2 | `codex/m2-continuous-interaction` | M1 与 LANG 集成验收基线 |
| M3 | `codex/m3-world-state` | 稳定任务/状态协议基线 |
| M4 | `codex/m4-experience` | M3 验收基线 |
| M5 | `codex/m5-ecosystem` | 核心与共享策略验收基线 |

这些是开发分支规划，不是长期分叉的独立记忆引擎。后续改动以小 PR 集成，避免两套契约持续分化。

**每次更新进度时**

1. 先确认实际分支、未提交改动及当前请求范围，读取本文件和对应方案。
2. 只把有实现与验证证据的项标记完成；实现、验证、宿主集成、发布分别记录。
3. 补充代码位置、测试命令/结果、限制及提交/PR/版本；本地路径只能作为当前环境证据。
4. 更新本文件的日期、状态和下一项；执行发生偏移时先修正方案，避免清单与代码分离。
5. 未满足共同门禁时，后续阶段保持待前置验收；未经当前任务授权不自动发布。


**M1 最终本地验收与 7.25.0 发布记录（2026-11-27）**

- Python 3.12 全量：1203 通过、2 跳过；Python 3.13 全量：1203 通过、2 跳过。各自启用真实 Hermes 源码，跳过项为独立启用的 Conduit HTTP 集成和既有三元组样例的“未抽出三元组”分支。保留既有 Starlette/httpx 弃用提醒。
- 真实 Hermes + 官方 Conduit 0.202.2 的集成专项：2 通过，包含真实 HTTP 路由的开场事实及历史检索；无真实音频、模型调用或用户服务器访问。Hermes 基线 `1047b6411692fccadc49dece77a1f24a87639f87`。
- 本轮完成 StoreContext 核心闭环及画像/待跟进持久任务；LANG-01 仅交付元数据，LANG 其他项与 M2–M5 保持待开发。
- v7.25.0 已发布；包、三份 Hermes manifest 与依赖下界同步。严格 Twine 检查、全新离线环境安装、实际 Release smoke 脚本、安装后双档案核心流程及 MCP stdio 验证通过。发布 wheel 的 Python/manifest 内容与测试提交逐文件一致，CI 两份产物 SHA256 与 PyPI 一致。
- [PR #40](https://github.com/sixgodgit/nyx/pull/40) 已合并。实现/标签提交 `67dc1a602d7793593444ef792b329f3d3ed43eae`；主分支合并提交 `abbebd1249aebacb214bd52c7aed230b245ddcc1`，合并时与标签树完全相同。
- [四版本 CI #46024999959](https://github.com/sixgodgit/nyx/actions/runs/46024999959)：Python 3.10–3.13 各 1202 通过、3 跳过；真实 Hermes/Conduit 为独立可选集成，另有既有三元组样例跳过分支。
- [Release #46025280727](https://github.com/sixgodgit/nyx/actions/runs/46025280727)：四版本测试、构建、干净 wheel smoke 和 OIDC PyPI 发布全部成功。先确认 PyPI 7.25.0 可下载，再合并主分支安装清单，避免新依赖下界早于包上架。
- [GitHub Release](https://github.com/sixgodgit/nyx/releases/tag/v7.25.0) 于 2026-11-27 发布，非草稿、非预发布；[PyPI 7.25.0](https://pypi.org/project/nyx-memory/7.25.0/) 已实测可读。GitHub 附件上传端点返回 401，Release 提供相同已校验 PyPI 产物的直接下载链接和 SHA256，源码归档由标签提供。
- [发布页面](https://github.com/sixgodgit/nyx/releases/tag/v7.25.0)、[Release 工作流](https://github.com/sixgodgit/nyx/actions/workflows/release.yml)、[CI 工作流](https://github.com/sixgodgit/nyx/actions/workflows/ci.yml)。外部发布已按上述 Release、Actions 与 PyPI 独立核验。


**LANG-00/02 首批交付（2026-11-27，语言分支）**

- 当前交付与公开 7.25.0 分开：分支 `codex/language-decoupling`，未合并主分支、未发布新包、未修改用户服务器。语言分支保留现有包版本作为本地构建基线，不覆盖同版本公开包。
- 冻结基线 `134f7c1` 早于任何本轮产品规则修改；60 个合成样例、12 个人物/事件组，四向中英文及混说。语料 SHA256 为 `2c8f9a8f2fd39ac81e7febee3fd0db8595792115c4eeae81e752913b6a4efd49`。这不是独立作者的盲测或开放域质量评估。
- 产品冻结提交 `96654ffb05d1057f83b11a571c79fb14166c5612`；相同冻结语料的两个报告见 [M1 基线](benchmarks/results/language_v1_m1_baseline.json) 与 [LANG-02](benchmarks/results/language_v1_lang02.json)。已知别名槽位匹配 0/4 → 4/4；各方向当前视图中过时偏好 2 → 0；历史证据召回保持原值，跨语言两个方向均为 2/12，不宣称检索质量已改善。
- `nexsandglass.language` 提供明确规则适配器、稳定 predicate 与带类型的精确实体别名；沿用原抽取器及其时间政策，不另建检索引擎。旧中文图谱关系在读取时兼容映射，原文/ID/来源不重写，历史冲突不自动合并。
- 画像处理器从版本 4 升至 5，只经 M1 持久任务重建派生视图。条件或不确定过敏声明完整保留，人物和信任边界独立于语义键。完整否定、时区、模糊日期、事件关联仍由 LANG-03 实施。
- Python 3.12 / 3.13 全量各 1244 通过、2 跳过，均启用真实 Hermes 源码集成；新增适配器测试 41 项已包含在全量中。既有 Starlette/httpx 弃用提醒保留。
- [语言分支](https://github.com/sixgodgit/nyx/tree/codex/language-decoupling) 的草稿 PR 单独展示四版本 CI 和审阅状态；本地验证、外部 CI、合并及发布分开记录。
- 官方 Conduit 0.202.2 的真实 HTTP 集成专项：1 通过（Hermes 已纳入两轮全量）。wheel/sdist 构建、严格 Twine 校验、全新离线安装及安装后 Provider 语音事实验证通过；实际渲染保留最新英文更正、原始中文记录仍在，trace 的发送/应用状态仍为未知。未进行真实音频或用户服务器检查。


**LANG-03 实现与终验（2026-11-27，语言分支）**

- 实现范围：[时间与更正政策](docs/language-time.md)。新增原观察时刻、locale、timezone 与输入语言的持久框架；同事务绑定 canonical 记录，不改旧原文、ID、来源或授权。已有记录保留旧语义；导入只有 epoch 而缺少原时区时标记未知，不采用今天的档案配置猜测“明天”。
- 日期规则明确 `next Wednesday` 为下一 ISO 周的周三；模糊数字日期、无时区、夏令时空缺/重复时刻保留歧义。显式否定在 Fact、图谱存储/读取、工具当前值和历史时间线中保留 `not:` 标签及极性；可追溯旧值、否定和重新肯定。条件/疑问/不确定或无法定位当前区间的历史偏好不晋升为当前事实。
- 取消/改期绑定主体、明确命名锚点及日期，目标必须唯一；多候选保留计划，外部/助手内容不取消主人事项。画像处理器 v6、待跟进 v2 经持久任务重建，时间框架/来源变化使投影事务性失效。删除恢复、乱序重放与档案隔离均在专项范围。
- 产品/评测冻结提交 `e00f471aaba46cdc61b91ee5723f90e3d96393ce`。Python 3.12 / 3.13 全量各 1304 通过、2 跳过，均启用真实 Hermes 源码集成；新增 58 项语言时间/断言测试与 2 项租约恢复测试已纳入全量。保留既有 Starlette/httpx 弃用提醒。[四版本 CI #46065881010](https://github.com/sixgodgit/nyx/actions/runs/46065881010) 在 `e3461c7` 通过，Python 3.10–3.13 各 1303 通过、3 跳过；CI 未启用外部 Hermes/Conduit 集成，另有既有三元组样例跳过。此提交的产品代码与冻结提交一致。专项另检查真实工具输出与历史时间线，避免字段精简丢掉否定。
- 冻结语料提交 `530dcd0` 先于产品修改；17 个合成样例 SHA256 为 `38467996e0cad233c5df4e6920de9fe0b51d7653c303d7087a1953586f46d329`。[原行为基线](benchmarks/results/language_time_v1_baseline.json)的画像/事件为 2/9，[LANG-03](benchmarks/results/language_time_v1_lang03.json)为 9/9；新时间 API 另有 8/8 合规样例，没有可比旧 API 基线。评测在该提交的干净检出执行，报告 `code_dirty=false`。
- [原 60 例复测](benchmarks/results/language_v1_lang03.json)保持 LANG-02 数值：画像各方向 12/12、过时偏好 0、精确别名 4/4；同语言历史证据 10/12、混说 12/12、跨语言两个方向各 2/12。以上为实现者编写的回归/合规样例，不是独立盲测、开放域理解或模型回答利用率证据。
- 真实 Hermes 基线 `1047b6411692fccadc49dece77a1f24a87639f87`；官方 Conduit 0.202.2 的 HTTP 专项 1 通过。官方插件在 Nyx 未就绪时兼容返回 200/空 context，不能把 provider/available 标签当作记忆已送达；就绪后实际事实与额外历史检索均经真实 HTTP 路径验证。没有真实音频、模型调用或用户服务器访问，trace 发送/应用状态仍未知。
- wheel/sdist 构建、严格 Twine 检查及全新离线安装通过；安装后的真实 Provider 保留最新否定、旧原文，工具与历史时间线保留否定标签，夏令时歧义不生成计划。132 个已打包 Python/manifest 文件逐个与产品源码一致。版本仍为本地验证用 7.25.0，未覆盖公开包；没有新标签、合并或 Release。
- 验证时修正了旧档案隔离测试对异步恢复索引的时序假设：显式执行 `semantic.index_pending()` 后验证已恢复的派生向量。首轮 [CI #46065121861](https://github.com/sixgodgit/nyx/actions/runs/46065121861) 的 3.10/3.11 通过，3.12/3.13 暴露 2005 条积压在 1 秒冷启动期限内未补齐。已消除有进展批次的固定等待，并仅对匹配画像规则的句子做断言/时间分析；保留 1 秒产品边界与原积压测试。另有两项真实租约检查验证停滞时仍超时、过期后可恢复；最终全量顺序执行；上述修复后的四版本 CI 全部通过。
- [草稿 PR #41](https://github.com/sixgodgit/nyx/pull/41)继续承载 LANG 分支；下一步为 LANG-04 召回融合，随后 LANG-05/06。M2 仍待完整 LANG 门禁验收。


**LANG-04 实现与验收（2026-11-27，语言分支）**

- 实现及边界：[跨语言历史召回](docs/language-recall.md)。新增有界概念/主题查询计划，复用原倒排，不重写原话、ID、索引词法政策或语言元数据；候选必须重新匹配唯一存活的 canonical 原文。与词法/可选向量做 RRF 融合，保留精确匹配优先、来源标注、删除、档案隔离、截止时间和最终完整证据预算。
- 模型相似度不能越过已识别的类型、限定词或人物冲突；原有语义分数及背景门槛未调参。别名状态有 no_terms/ready/bounded/unavailable，模型配置和就绪情况继续由 semantic.stats 报告；未给 ContextPacket 增加能力状态字段。缺少语义能力时仅提供有限词法等价，不宣称开放翻译。
- 冻结基线 `b02a5ff` 的产品树与 LANG-03 相同；28 例带干扰的合成语料 SHA256 `c036fe34f429755b302dae388416c87af3d2bf1e69b8f490e43b724275423a0f`。产品/评测冻结提交 `d3f876ed20747e5f43863317bdf9272edcc70b50`；前后报告均来自干净产品检出，分别保存于 benchmarks/results，详见说明中的链接。开发/留出分组仍为实现者合成回归，不能视为独立盲测。
- 无向量：别名目标证据 0/12 → 12/12，结构化主题 0/4 → 4/4，开放式改写 0/8 → 0/8，指定负例 0 → 0。真实本地模型：别名 9/12 → 12/12，结构化主题 4/4 → 4/4，开放式改写 3/8 → 3/8，指定负例命中 2 → 0。目标外记录另行计量；没有宣称完全消除无关召回或提高了开放式理解。
- 真实模型 sentence-transformers/paraphrase-multilingual-MiniLM-L12-v2 固定 revision `e8f8c211226b894fcb81acc59f3b34ba3efd5f42`，CPU/384 维、Torch 2.6.0+cpu、sentence-transformers 3.4.1、transformers 4.49.0。原始确认仍不等模型；评测单独等待后端就绪。仅在独立验证环境安装依赖/缓存模型，未捆绑权重或修改默认模型；测量时离线推理，无外部推理请求或模型回答调用。未选用付费 API，真实 API 质量未测，既有协议/故障测试单独保留。
- 原 60 例无向量复测：跨语言两个方向历史证据各 2/12 → 10/12，同语言各 10/12 → 12/12，混说保持 12/12；画像各方向 12/12、过时偏好 0、已知别名 4/4。未知对象的跨语言问题仍会漏召回。LANG-03 的时间 8/8、画像/事件 9/9 保持通过。
- Python 3.12 / 3.13 全量各 1341 通过、2 跳过，均含真实 Hermes 源码集成；37 项新增专项已纳入全量，覆盖词法类型/限定词/人物边界、模型冲突、原文及预算、失效请求、删除恢复、并发档案、外部/污染来源、失败降级、单字别名和陈旧/歧义 canonical 绑定。保留既有 Starlette/httpx 弃用提醒。[四版本 CI #46069054407](https://github.com/sixgodgit/nyx/actions/runs/46069054407) 在 `d5ef618` 通过，Python 3.10–3.13 各 1340 通过、3 跳过；CI 未启用外部 Hermes/Conduit 源码集成，另有既有三元组样例跳过。该提交的产品/测试与冻结提交一致。
- 官方 Conduit 0.202.2 真实 HTTP 专项 1 通过；在已有路由检查中新增英文查询到达中文花生过敏原话的验证。Provider 预取保留未确认条件，trace 发送/应用仍未知；没有用户服务器、真机音频或模型利用率验证。
- wheel/sdist 构建、严格 Twine 检查、全新离线安装通过；装好后的真实 Provider 跨语言预取、原始证据/限定词、删除恢复和无向量文件检查通过，134 个 Python/manifest 文件与测试源码一致。版本仍为本地验证用 7.25.0，没有合并、标签、发布或覆盖公开包。
- [草稿 PR #41](https://github.com/sixgodgit/nyx/pull/41)继续承载语言分支。下一项 LANG-05，随后 LANG-06；M2 仍待共同验收，开放式语义质量需更广的后端与独立语料评估。


**LANG-05 实现与验收（2026-11-27，语言分支）**

- [呈现分离](docs/language-presentation.md)：新增显式 recall_presented、PresentationOptions/DisplayTranslation 与 FactPresentation；原始 recall_request、缺省 packet/trace 导出及事实工具字段保持兼容。显示框架和回答偏好不改写原话、canonical ID、语义键、来源、时区或回复偏好记忆事实。
- Hermes 新增可选 response_language / NYX_RESPONSE_LANGUAGE，默认空，区别于输入语言和终端 lang；按档案绑定、持久化前验证。中英文框架及明确的其他语言回退已实现。请求语言须与呈现目标一致，变更继续受 M1 关联校验约束；宿主/模型是否实际遵循提示未知，未加入 M2 调度。
- 译文由可信宿主显式提供，绑定 section/item、原证据 ID 元组、原渲染单元 SHA256 和目标语言。原文先准入，译文只可作为标记未核验的配对显示数据，不得挤掉任何已选原证据；所有框架/译文计入同一配额，过期后不返回正文/引用，也不报告译文已使用。没有自动翻译、语义等价验证、外部模型调用或写回。FactPresentation 将原始导出与显示标签分开，保留否定、时间状态、暂缓状态和证据原文；不将显示声明晋升为信念。
- 合规样例在产品修改前冻结于 `8cefebf`：12 例 SHA256 `e8cb1ab48958ce1d4f2f868ace302e3ad445ddb4fbfdb31ec0bb26a9d1c5f617`；产品/评测冻结提交 `9c304b1361b387a2677ccfd4fd9b484194ade6c5`。报告 [language_presentation_v1_lang05](benchmarks/results/language_presentation_v1_lang05.json) 12/12、code_dirty=false；这是新 API 合规检查，没有等价旧 API 基线，不是翻译或模型回答质量证明。
- 旧基线复测：原 60 例跨语言历史证据各 10/12、同语言/混说 12/12，画像各方向 12/12、过时偏好 0；LANG-03 时间 8/8、画像/事件 9/9；LANG-04 无向量别名 12/12、结构化主题 4/4、开放改写 0/8、指定负例 0 均保持。其余新报告见 benchmarks/results。LANG-04 已记录本地模型开放改写 3/8，本轮未重测或声称改善模型质量。
- Python 3.12 / 3.13 全量各 1382 通过、2 跳过，均启用真实 Hermes 源码集成；41 项新增呈现测试纳入全量，覆盖默认兼容、来源/摘要/目标绑定、多条译文引用、预算/字符/必需健康、处理中超时、事实协议、配置验证、双档案并发及新读取的删除恢复。保留既有 Starlette/httpx 弃用提醒。[四版本 CI #46072775756](https://github.com/sixgodgit/nyx/actions/runs/46072775756) 在 `cf8e4aa` 通过，Python 3.10–3.13 各 1381 通过、3 跳过；CI 未启用外部 Hermes/Conduit 源码集成，另有既有三元组样例跳过。该提交的产品/测试与冻结提交一致。
- 真实 Hermes 基线保持 `1047b6411692fccadc49dece77a1f24a87639f87`。官方 Conduit 0.202.2 HTTP 专项 1 通过，新增中文回答框架同时到达开场/历史检索接口、原记忆日志不变的检查；trace 发送/应用仍未知，无用户服务器、真实音频、实际回复语言遵循或模型利用率验证。
- wheel/sdist 构建、严格 Twine、全新离线安装通过；安装后验证回答框架、原文旁的引用译文、canonical 原文不变、清空配置回到旧输出，135 个 Python/manifest 文件与源码一致。版本仍为本地验证用 7.25.0，没有合并/标签/发布或覆盖公开包。
- [草稿 PR #41](https://github.com/sixgodgit/nyx/pull/41)继续承载分支。下一项为 LANG-06 中英四向、混说及宿主共同验收；M2 继续等待该门禁。

**issue #39：Windows 遗忘与恢复修复（2026-11-27）**

- [issue #39](https://github.com/sixgodgit/nyx/issues/39) 已经 [PR #42](https://github.com/sixgodgit/nyx/pull/42) 合入 main `0efcbb4f27caf50fc9316a500c93dbe3c425102d`，issue 已关闭；[主分支六项 CI #46078436427](https://github.com/sixgodgit/nyx/actions/runs/46078436427) 全部通过。修复已随 7.26.0 发布，未访问或修改用户服务器。LANG-06 尚未实施，M2 门禁保持不变。
- `_redact_journal` 与 `_redact_backup` 的读取句柄在原子替换之前显式关闭，重写保持流式处理和原有 journal lock。Windows CI 发现直接并发索引写入也会碰到替换冲突，`_write_idx` 改为使用既有可重入索引锁，与重建和后台持久化协调；未修改锁的授权边界。
- 日志与备份使用字节流保留 LF/CRLF、混合换行及末尾无换行；恢复仅替换已验证的脱敏占位行。保存恢复原文时按物理行处理，避免 U+2028/NEL 被 `str.splitlines()` 错拆并截断原文。保留原 ID、未删除内容及行位置。重复 Windows CI 又发现另一进程的短暂读取也可能阻止替换，因此 `atomic_write` 仅对 Windows WinError 5/32/33 最多重试 6 次，总等待 0.31 秒；只重试替换，不重复写入或删除逻辑。其他平台保持原有行为；持续占用或读取失败仍报错、保留原文件并清理临时文件，无权限绕过或非原子降级。
- 新增 23 个回归场景，包含可在 POSIX 复现的 Windows 文件共享限制、流式读写约束、主日志/备份完整往返、Unicode 分隔符、重试耗尽/不适用/成功分支、故障清理与原生 Windows 对照。首次回归明确复现旧代码的句柄/EOL 错误；Unicode 截断亦在补修前复现。最终本地删除/恢复/并发/分配故障子集为 **63 通过、1 跳过**，跳过项仅需原生 Windows。
- 最终产品提交 `3e461ead21fe5b938ba9fd0cdb62bf3c64d2eb30`：Python 3.12 与 3.13 启用真实 Hermes 源码的全量测试分别 **1404 通过、3 跳过**。与下列子集及集成存在重叠，不相加为新的通过总数。保留既有 Starlette/httpx 弃用提醒。
- [源代码 CI #46076733803](https://github.com/sixgodgit/nyx/actions/runs/46076733803) 全部通过：真实 Windows Python **3.10、3.14 各 64 通过、无跳过**，每版本还额外重复两轮并发子集，各轮 **6 通过**；Linux Python 3.10–3.13 各 **1403 通过、4 跳过**。CI 未启用真实 Hermes/Conduit 源码集成；Windows 矩阵覆盖上述高风险子集，并非宣称完整测试集已在 Windows 通过。额外压力轮次保留在后续 PR 的 CI 门禁中，不能与全量结果累加。
- 官方 Conduit notifier **0.202.2 / `8c157894c95df03b2f4a4306d9eb8e1a27c786c1`** 加真实 Hermes 源码的 HTTP 集成复测 **1 通过**，涵盖删除/恢复后的下一次 context 与跨语言 recall。该版本冷索引会返回 200/空 context，使用已有 `CONDUIT_EXPECT_CONTEXT_FALLBACK=1` 明确验证其实际回退行为，不把 provider 标签或空 context 当作事实可用；未验证真机语音或模型利用率。
- wheel/sdist 构建及 `twine check --strict` 通过；全新隔离环境离线安装候选 wheel，五种原文/换行场景的主日志与备份均删除后逐字节恢复，且未删除记录与原 ID 保持。包内 **136 个 Python/manifest 文件**与已测源码逐字节一致，不含数据库或模型文件。仍使用 **7.25.0 作为本地候选构建版本**，未覆盖该版本的公开包。

**7.26.0 发布准备（2026-11-27）**

- 用户已明确授权发布。发布分支 `codex/release-7.26.0` 从已验证 main `0efcbb4` 创建，保留此前全部成果；本轮只同步版本、清单及交付文档，不新增运行时功能。
- 包版本、打包 manifest、两份仓库安装 manifest/依赖下界及中英文 README 统一为 7.26.0。先在发布分支完成全量、安装和实际流水线预演，再推标签发布；确认 PyPI 新包可下载后才把依赖下界合入 main，避免主分支安装指向尚未上架的包。
- 发行范围为 LANG-00 至 LANG-05 和 issue #39；LANG-06 共同验收、M2 自动逐轮语音调度及用户服务器/真机仍未完成。既有评测限制保留，不把发布当作语言等效、模型利用率或具身任务效果证明。
- 正式发布、产物哈希、流水线与主分支集成结果在完成后另行补记；当前仅是发布准备状态。

**7.26.0 正式发布记录（2026-11-28）**

- [GitHub Release v7.26.0](https://github.com/sixgodgit/nyx/releases/tag/v7.26.0) 已于 2026-11-28 发布，非草稿、非预发布，公开页面实测 HTTP 200；[PyPI 7.26.0](https://pypi.org/project/nyx-memory/7.26.0/) 的 wheel/sdist 均已上架且未撤回。
- 版本准备已经 [PR #43](https://github.com/sixgodgit/nyx/pull/43) 合入 main。标签 `v7.26.0` 指向 `358367c1a21bd2b05b6095e24b2f01b728541bd6`，与已完成的[主分支六项 CI #46079666903](https://github.com/sixgodgit/nyx/actions/runs/46079666903) 完全相同，包含 Linux 四版本全量及 Windows 3.10/3.14 专项与重复并发压力验证。
- [正式 Release 流水线 #46179802304](https://github.com/sixgodgit/nyx/actions/runs/46179802304) 的 Python 3.10–3.13 全量、构建/干净 wheel smoke、标签一致性及 OIDC PyPI 上传全部成功。此前只有准备分支、没有标签，因此不会自动触发本流水线；本轮补齐标签和正式 Release。
- 发布候选包隔离验证：Python 3.12 全量 **1404 通过、3 跳过**，启用真实 Hermes 源码；官方 Conduit 0.202.2 的实际 HTTP 集成 **1 通过**，保留其已记录的冷索引回退选项。复用既有测试依赖，并在专用环境安装 7.26.0，避免旧 7.25.0 安装包与源码版本混用。跳过项及各轮重叠不累加为新全量数。
- 从公网 PyPI 在全新环境安装 7.26.0，通过五种日志/备份逐字节删除恢复、跨语言召回/呈现与遗忘恢复检查。所有 **136 个 Python/manifest 文件**在源码、CI wheel 与公网安装之间逐字节一致，未混入数据或模型。CI 两份产物 SHA256 与 PyPI 完全一致：wheel `0199890d4bedd14f7f7e3531e0fde4541070a86d097730185bc8ad6879e2ef27`；sdist `8ef1f8806008e55f5fa823be9676542aa7275b1980fa6a033e6d14e5cb462495`。
- GitHub 附件上传端点返回 401；正式 Release 正文已提供上述相同已校验产物的 PyPI 直接下载链接与 SHA256，源码归档由正式标签提供。GitHub Release 本身已公开可用。
- 发布后的本次变更仅补记外部结果和当前进度，并将 Changelog 日期对齐实际发布日；运行时代码及 manifest 与标签保持一致。未访问、部署或重启用户服务器；LANG-06、M2 调度与真机模型利用率仍待验收。

**README 可读性整理（2026-11-28）**

- 文档分支 `codex/readme-refresh` 基于 main `0f8c63d`，重写中英文首页：847 / 726 行分别缩至 273 / 265 行。统一标题、徽章、导航与章节层级，优先展示 Hermes/MCP/Python 接入、记忆控制、常用配置和 7.26 的实际能力。
- 完整安装选项、模块、配置、工具、隐私、FAQ 与历史版本说明移入 [English reference](docs/reference.md) / [中文参考手册](docs/reference.zh-CN.md)；全部历史评测表、方法、失败案例、许可与复现命令移入 [English benchmarks](docs/benchmarks.md) / [中文评测](docs/benchmarks.zh-CN.md)。历史数字保持原版本语境，未重新运行质量或性能基准。
- 保留 `privacy`、`benchmark`、`known-limitations`、`mcp-tools` 锚点及原项目归属；校正旧版“日志可重建全部元数据”、单进程单目录和语言显示等说明，新增共同预算、观察时间框架与回答偏好的入口。LANG-06 与逐句语音召回继续标为待完成。
- 本地校验 192 处仓库链接/锚点、JSON 配置和代码围栏通过；迁移前后中英文评测表逐行一致。两个 Python 入门示例均在临时目录用已发布 7.26.0 包执行通过，MCP 工具数量与实际导出匹配。
- GitHub Markdown 与 PyPI Markdown 渲染通过；实际 Chromium 检查中英文各 1440px / 390px 视口，页面无横向溢出、徽章无破图，已查看桌面和窄屏截图。构建与启用 Markdown 渲染器的严格 Twine 校验通过。
- 本次只交付文档，不更改运行时代码、版本或已发布的包。审阅、CI 与主分支合入状态由文档分支的 PR 独立记录。


**LANG-06 共同验收（2026-11-28，独立分支未发布）**

- 分支 `codex/lang06-acceptance` 基于已合入 README 的 main `14c1e97`；[共同验收说明](docs/language-acceptance.md)与[机器门禁](benchmarks/results/lang06/candidate/gate.json)记录已测和未测边界。放行范围为已有无向量/固定本地模型的文本与启动路径上的 M2-01 内核实施；合入前保持分支状态，不等于完成 M2 自动语音调度。
- 联合语料先在 `1a06740` 冻结。安装包检查发现派生主体也需过滤后，改用被排除来源 ID 统计；用同一加强后的 runner 在干净对照 `6ca5e86`（产品树等于 main 基线）及干净候选 `d6f09e4` 重测，无向量与真实本地模型均从 **17/30 → 30/30 契约通过**。此前 19/30 仅为较弱完整原文检查的诊断值，不沿用为最终对照。
- 修复两处运行时文件：最终相关性路径先执行已知对象/限定词/主体冲突检查；补充本人常见身份字段与抽取器产生的已知亲属主体。阻止词面/派生路径绕过过滤，保留多人比较、未知线索、原始候选 API、来源信任、ID 和存储契约。
- 28 个必达原文目标在两种配置下均 **28/28**；另两个质量探测单列，无向量对未知杯子位置改写仍未召回。既有 60 例、17 例时间、12 例呈现和 28 例历史检索保持已冻结分项水平；开放改写仍为无向量 **0/8**、真实本地模型 **3/8**，没有宣称语言等效或开放理解提升。
- 八份共同门禁报告都绑定 `d6f09e488178fb29c5ab8ab3eb4d68da31db56cb` 与原语料 SHA，code_dirty=false；固定 CPU/384 维模型与五个关键文件哈希、真实宿主源码快照受门禁检查。无向量及本地模型联合测量的 socket 连接尝试均为 **0**。缺报告、错源码/语料、缺失方向、伪就绪与关键契约失败会阻止放行。
- 真实 Hermes `1047b64` 与官方 Conduit 0.202.2 `8c15789` 的五组中英/混说检查 **5/5**：MemoryManager system/prefetch、两个实际 HTTP 路由及工具遗忘/恢复，均保留完整原话和限定条件。仅宿主配置/内置记忆读取使用临时夹具；保留真实 provider 发现、hooks、工具、存储与路由。发送/应用状态未知，未访问用户服务器、未测 Dashboard 登录、真机音频或模型利用率。
- Python **3.12 / 3.13 全量各 1463 通过、2 跳过**，包含新增联合、报告故障注入、宿主源码检查和真实 Hermes/Conduit 集成。跳过项为 Linux 上的原生 Windows 共享语义及既有未抽出三元组场景；保留既有 Starlette/httpx 弃用提示。各轮不累加。
- wheel/sdist 构建、严格 Twine 与独立环境离线安装通过；实际安装包验证条件/本人邮箱过滤、provider 召回、预算与逐字节删除恢复。包内 **136 个 Python/manifest 文件**与冻结产品源码完全一致，不含数据库/模型。[候选产物校验记录](benchmarks/results/lang06/candidate/package-validation.json)仅指私有验证产物，未上传或覆盖公开 7.26.0。
- 分支审阅及 Linux 四版本/Windows 专项 CI 在本次 PR 独立记录；Linux CI 自动校验冻结报告并运行当前源码的无向量联合回归，不重新推理本地模型。后续提交仅同步报告、文档及此项 CI 校验；未自动合入 main、打标签或发布。下一项 **M2-01 有界工作记忆与任务状态**，API、ASR、订阅逐轮调度和真机效果继续按 M2 分项验收。


**7.26.1 发布准备（2026-12-01）**

- 用户已授权直接发布。LANG-06 已经 [PR #45](https://github.com/sixgodgit/nyx/pull/45) 合入 main `9982670eed912b058a222c348a00edf23addad5c`；分支最后提交 `365d767` 的[六项 CI #46190449863](https://github.com/sixgodgit/nyx/actions/runs/46190449863)全部通过，合并前已完成两个 Python 版本全量、真实模型/宿主与安装验证。历史报告继续绑定原冻结提交，不改写为新测量。
- 发布分支 `codex/release-7.26.1` 同步补丁版本、三份 manifest/依赖下界、当前说明，并为 Release 加入与 CI 相同的冻结报告门禁，不新增运行时功能。补齐独立的 GitHub Release job：只在标签的 PyPI 上传成功后创建正式 Release，并上传同一份 wheel/sdist 与哈希；仅此 job 申请 contents:write，不改变 PyPI OIDC 权限。完成候选验证后推送新标签；PyPI 可下载后再将新依赖下界合入 main，避免安装指向未上架的包。
- 此条为发布准备，不代表 GitHub/PyPI 已发布。最终公开状态、流水线、产物哈希及 main 同步结果在完成后另行记录；M2 实现、真机语音和模型利用率仍未完成。


**7.26.1 正式发布记录（2026-12-01）**

- [GitHub Release v7.26.1](https://github.com/sixgodgit/nyx/releases/tag/v7.26.1) 与 [PyPI 7.26.1](https://pypi.org/project/nyx-memory/7.26.1/) 均已公开，非草稿、非预发布、未撤回。GitHub 两个二进制附件均可直接下载；这是新版本，未覆盖公开 7.26.0。
- 标签固定在 `0e44aa52dfe8ffd2fc5f9bbebe36637126a3b21c`，与[发布候选六项 CI #46762365952](https://github.com/sixgodgit/nyx/actions/runs/46762365952)同一提交，包含四版本 Linux 与原生 Windows 3.10/3.14 专项及重复并发压力。
- [正式 Release 流水线 #46763104002](https://github.com/sixgodgit/nyx/actions/runs/46763104002) 的四版本测试、构建/干净 wheel 检查、OIDC PyPI 上传及新增 GitHub Release job 均成功，共七项。GitHub Release 在 PyPI 成功后自动创建，附件复用同一个 dist artifact；冻结 LANG-06 报告门禁也通过，没有在 CI 伪造或重新声称模型推理。
- 发布候选本地 Python 3.12 / 3.13 全量各 **1463 通过、2 跳过**，均启用真实 Hermes/Conduit 源码集成；严格 Twine、零运行时依赖环境安装与实际 provider 过滤/召回/遗忘恢复通过。3.12 宿主测试环境补齐 `python-dotenv==1.2.4`、`PyYAML==6.0.3` 后重新完成全量；这两项是宿主测试依赖，不加入 Nyx 默认依赖。各轮结果不累加。
- 从公网 PyPI 在全新环境安装 7.26.1，验证原文/条件、本人/家人邮箱过滤、provider 召回、预算与逐字节删除恢复。包内 **136 个 Python/manifest 文件**在标签、CI wheel、公网 wheel 与实际安装之间一致，未混入数据库/模型文件；两个 Hermes memory entry points 与两个配套插件均可发现。
- CI artifact、GitHub 附件与 PyPI 二进制 SHA256 全部一致：wheel `41b1127d1eef01f6ffc4757770399d38b08e365956314ac7af6c541f7a0fa159`；sdist `956d7fbda25ed825a3d7207aadb2237ec0b63ebe7e3831f774c0950f3704a00a`。完整[公开产物校验记录](docs/releases/7.26.1-validation.json)保留来源标签、公开时间与已测边界。
- 确认新版可下载后同步 main 的三份 manifest/依赖下界与当前进度；发布后的记录提交只更改文档，运行时和清单与正式标签一致。M2-01 尚未开发，真机音频、ASR、逐轮语音调度及模型利用率仍待后续阶段；未连接或部署用户服务器。

**M2-01 工作记忆内核（2026-12-05）**

- 复核确认 Conduit 自动召回和断句修复已合入，原生 Xcode Smoke 和 CI Gate 通过，两个提交均包含在 iOS build 296。notifier 已合入可选有界参数，Nyx 草稿 #47 六项 CI 通过。实机、模型采用及上游审阅遗留项单独跟踪。 [自动召回](https://github.com/kaishi00/hermes-conduit/pull/3936) · [断句修复](https://github.com/kaishi00/hermes-conduit/pull/3944) · [notifier](https://github.com/kaishi00/hermes-conduit-notifier/pull/1315) · [Nyx 草稿](https://github.com/sixgodgit/nyx/pull/47) · [上游遗留项](https://github.com/kaishi00/hermes-conduit/issues/3938)
- `codex/m2-continuous-interaction` 从 main `b97fec5` 创建。工作记忆使用显式 StoreContext 和会话，绑定当前任务、场景版本和 canonical 来源。复用原有召回路径，支持待办引用、切换时淘汰旧结果和宿主发送确认。任务状态只驻留内存，宿主可从可信输入重放。 [宿主契约](docs/plans/m2-continuous-interaction.md#m2-01-宿主契约)
- Python 3.12 和 3.13 各 **1474 项通过、2 项跳过**，包含 11 个新增工作记忆用例及实际 Hermes/notifier 源码集成。跳过项是原生 Windows 文件共享测试和既有三元组用例。冻结 LANG-06 门禁、wheel/sdist 严格检查及全新环境离线安装后的工作记忆冒烟测试均通过。分支候选可供本地审阅，现网启用需后续宿主接入和发版。

**Hermes 相邻轮次宿主接入（2026-12-05，本地分支）**

- 已通过实际 Hermes 插件发现和 `MemoryManager.on_turn_start / prefetch_all` 演练同一来源的中英文追问、访客隔离和跳轮失效。工作记忆只保存档案内的单一来源引用，继续使用原有日期、语言及共享预算。宿主生成记录中的发送和采用状态保持未知。
- notifier 使用共享的 `conduit-voice`，手机逐轮自动召回已发布，通话之间的焦点隔离仍需要独立的通话 ID。当前宿主试验使用临时档案及合成对话。 [接入条件和例子](docs/plans/m2-continuous-interaction.md#hermes-相邻轮次接入)
- Python 3.12 与 3.13 各 1484 项通过、2 项跳过（原生 Windows 文件共享及既有三元组场景）。真实 Hermes 和 notifier 源码参与两轮回归。LANG-06 冻结证据门禁、wheel/sdist 严格检查及全新环境离线安装后的 provider 续接均通过。

**2026-12-07 · M2 的 GPT-Live 相邻轮次验收**

- Nyx 分支 `codex/m2-voice-turn-scope` 整合 M2 工作记忆与有界语音召回。配套本地提交为 Conduit `63861f6`（`codex/gpt-live-turn-scope`）和 notifier `f51968d`（`codex/voice-turn-scope`）。
- Python 3.12、3.13 各 1526 项通过，均跳过 2 项（本轮未抽取三元组、原生 Windows 文件共享）。使用实际 Hermes 模块和 notifier 路由的进程内 HTTP 检查共 23 项通过，包括同通话的中英追问、旧修订、已遗忘来源和未入队结果。既有 LANG-06 冻结报告门禁通过。
- notifier 的记忆路由、兼容性与插件元数据检查共 131 项通过。Conduit 的可移植 Swift 协调器和转写测试共 35 项通过，覆盖入队结果、修订、连接更换及 JSON 编码。iOS 原生构建和真实语音回答的时机及采用率待验收。


**保险箱独立删除与私有模型核验（2026-12-14）**

- 7.28.0 将保险箱永久删除与记忆清理分离。7.29.0 加入可选的 Hermes 私有格式核验。
- 真 Hermes 记忆提供方加载器和 MemoryManager 通过合成凭证核验，覆盖主人请求、访客拒绝和固定返回状态。隔离 HTTPS 请求使用测试传输，实际模型服务和用户档案启用需部署后验收。
- [访问策略、启用方式和部署边界](docs/plans/vault-agent-access.md)

**保险箱服务隔离（2026-12-15）**

- 7.30.0 增加可选的 Linux 服务。以独立 UID 托管已有文件加密库，隔离和恢复保留编号和密文，至少七天后仍需逐条确认才可销毁。[部署与验收](docs/vault-service.md)
- Python 3.13 全量 1,569 通过、2 跳过。包括 Hermes 和 notifier 源码集成，使用该 notifier 已实现的冷启动内置快照回退预期。LANG-06 冻结证据检查通过。
- 断网 Linux 容器使用独立 UID、合成条目和回环 HTTPS 模型验证操作员与 Hermes 双审批、服务身份、不可直接读文件、隔离、提前销毁拒绝及恢复。七天后的销毁和事务故障使用模拟时钟测试。示例单元通过 systemd-analyze verify。
- 生产档案迁移、在线模型及手机端可信作者与审批仍待部署验收。独立服务不改变 M2 真机验收状态。
