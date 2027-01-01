<div align="center">

<h1>Nyx · 夜神</h1>

**让个人 Agent 记得原话，跟得上变化。**

[![PyPI](https://img.shields.io/pypi/v/nyx-memory?color=6f42c1)](https://pypi.org/project/nyx-memory/) [![Python](https://img.shields.io/badge/Python-3.10%2B-3776ab?logo=python&logoColor=white)](https://pypi.org/project/nyx-memory/) [![CI](https://github.com/sixgodgit/nyx/actions/workflows/ci.yml/badge.svg?branch=main)](https://github.com/sixgodgit/nyx/actions/workflows/ci.yml) [![License: MIT](https://img.shields.io/badge/License-MIT-2ea44f)](https://github.com/sixgodgit/nyx/blob/main/LICENSE)

[English](https://github.com/sixgodgit/nyx/blob/main/README.md) · **简体中文**

[快速开始](#快速开始) · [记忆能力](#nyx-怎样使用记忆) · [GPT-Live](#conduit-gpt-live-语音) · [日常操作](#查找更正和遗忘) · [恢复](#配置与恢复) · [保险箱](#密钥保险箱) · [评测](#评测与证据) · [文档](#文档导航)

</div>

Nyx 是为个人 Agent 设计的**本地、单用户长期记忆层**。它保留记录的来源和时间，在对话中找回相关原话，也让你能查看、更正和遗忘记录。基础包只需 Python 3.10+，没有第三方运行时依赖，记录和基础检索无需模型或 API 密钥。

> **你上周说**　“我把备用铜钥匙放在蓝色抽屉里了。”
>
> **今天问**　“我的备用铜钥匙放在哪里？”
>
> Nyx 可以找回上周那条记录，供 Agent 说明你上次放钥匙的位置。钥匙现在是否还在那里，需要新的观察才能确认。

**[v7.39.0](https://github.com/sixgodgit/nyx/releases/tag/v7.39.0)** 新增 `nyx pulse-check` 离线自检，并修复了旧记录晚到时可能再次提起已撤回兴趣的问题。 [查看更新记录](https://github.com/sixgodgit/nyx/blob/main/CHANGELOG.md)

<a id="quick-start"></a>

## 快速开始

| 你想做什么 | 入口 | 何时调用记忆 |
| --- | --- | --- |
| 让 Agent 自动记住文字对话 | [Hermes](#安装或升级-hermes-记忆提供方) | 标准文字会话会自动记录和召回 |
| 语音聊天时自然追问 | [Conduit GPT-Live](#conduit-gpt-live-语音) | 开启共享后，兼容客户端可在开场和通话中请求记忆 |
| 在 Claude Code 等客户端使用工具 | [MCP](#mcp-客户端) | 客户端决定何时调用 `nyx_search` 等工具 |
| 在自己的程序里读写记忆 | [Python](#python) | 程序指定存储目录和读写时机 |

<a id="hermes"></a>

### 安装或升级 Hermes 记忆提供方

**可以直接把这段话发给负责安装的 Agent。**

> 请为当前 Hermes 档案安装或升级 Nyx 到 7.39.0。先预览变更，保留已有记忆、保险箱、数据目录和权限。如果已有其他记忆提供方、档案冲突或安全检查失败，请停止并说明原因。完成后验证 Hermes 能加载 Nyx，告诉我是否需要重启。不要把密钥、配置原文或备份发到聊天里。

**在终端运行安装器**

请在已安装 [Hermes](https://github.com/NousResearch/hermes-agent)、Git 和 [uv](https://docs.astral.sh/uv/) 的主机上，用运行 Hermes 的账号选择目标档案。

- 多档案用户可用 `--hermes-home` 指定绝对路径。
- 已有本地保险箱时，按[安装指南](https://github.com/sixgodgit/nyx/blob/main/docs/agent-setup.md)选择 `nyx-memory[vault]` 或 `nyx-memory[vault-keyring]`，保留版本号。
- 要求独立保险箱时，预览和应用都加 `--require-isolated`。

```bash
uvx --from 'nyx-memory==7.39.0' nyx setup --dry-run --json
```

上面的命令只预览变更。确认 `ok` 为 `true` 且 `actions` 符合预期后，再应用。

```bash
uvx --from 'nyx-memory==7.39.0' nyx setup --apply --json
```

看到 `ok=true` 和 `verified=true` 表示宿主核验通过。如果 `next_action` 为 `restart_hermes`，请重开终端会话，或在方便时执行 `hermes gateway restart`。安装器不会中断当前会话。

```bash
hermes memory status
hermes nyx status --json
```

检查提供方为 `nyx`、状态为 `available`。试着在普通文字对话里说出上面的钥匙示例，下一轮再问位置。也可以用 `hermes nyx search 铜钥匙` 检查原始记录。

<details>
<summary>手动安装、语义检索和导入旧对话</summary>

新版 Hermes 也可以直接安装官方插件。手动选择提供方会改变当前档案的设置。

```bash
hermes plugins install sixgodgit/nyx/hermes-plugin --enable
hermes config set memory.provider nyx
```

重启后按上面的步骤核验。需要本地语义检索时，安装路径选 `sixgodgit/nyx/hermes-plugin-vector`，首次使用会下载模型。要导入以前的会话，运行 `hermes nyx import`，查看清单后再确认。

[Hermes 完整指南](https://github.com/sixgodgit/nyx/blob/main/nexsandglass_hermes/README.zh-CN.md) · [旧版 Hermes 安装](https://github.com/sixgodgit/nyx/blob/main/docs/reference.zh-CN.md#installation)

</details>

<a id="mcp-tools"></a>

### MCP 客户端

以 Claude Code 为例，在目标 Python 环境中执行以下命令。

```bash
python -m pip install nyx-memory
claude mcp add nyx -- python -m nexsandglass.interfaces.sandglass_mcp
```

<details>
<summary>Claude Desktop 和其他使用 JSON 配置的客户端</summary>

```json
{
  "mcpServers": {
    "nyx": {
      "command": "python",
      "args": ["-m", "nexsandglass.interfaces.sandglass_mcp"]
    }
  }
}
```

若客户端找不到包，请将 `command` 换成已安装 Nyx 的 Python 解释器绝对路径。

</details>

重新连接客户端，确认工具列表中出现 `nyx_search`。MCP 提供搜索、读取原文、反馈等工具。自动记录文字对话依赖宿主集成。[查看完整工具表](https://github.com/sixgodgit/nyx/blob/main/docs/reference.zh-CN.md#mcp-tools)

<a id="python"></a>

### Python

安装 `python -m pip install nyx-memory` 后，在空目录中试运行。包名是 `nyx-memory`，Python 导入名保留为 `nexsandglass`。

```python
from nexsandglass.runtime import StoreContext, observe, recall

with StoreContext("./nyx-data").bind():
    observe("我把备用铜钥匙放在蓝色抽屉里了。", source="user")
    print(recall("我的备用铜钥匙放在哪里？").text)
    # 我把备用铜钥匙放在蓝色抽屉里了。
```

示例会写入 `./nyx-data`。接入真实应用时，宿主应根据用户身份选择存储目录，核对内容来源，只有用户本人的话才标为 `source="user"`。[结构化召回 API](https://github.com/sixgodgit/nyx/blob/main/docs/recall-contracts.md)

<a id="capabilities"></a>

## Nyx 怎样使用记忆

| 能力 | 在对话中有什么用 |
| --- | --- |
| **保留原话** | 为过滤后的原始记录分配 ID，保留来源与日期。工具输出等未经证实的内容带来源标记。 |
| **跨会话检索** | 结合全文、实体、TF-IDF 和已支持的中英文别名找回证据，可选本地或远程嵌入模型。 |
| **记住变化** | 区分事实生效时间与得知时间，处理支持范围内的偏好更正和否定，保留历史。 |
| **接住追问** | 上一轮只有一条可信来源时，Hermes 可为同一说话人的简短追问重新核对原文。宿主也可显式维护任务、场景版本和待办。 |
| **提供个人背景** | 将可信偏好、长期要求和临近日期的计划放进上下文。是否主动跟进由 Agent 决定。 |
| **控制上下文长度** | 在共享预算内选择完整证据，计入日期、来源和标题。诊断信息可追踪证据 ID，无需记录正文。 |

图片、录音和视频可以用 `hermes nyx media` 登记。内容理解需要另配后端，当前没有自动采集聊天媒体。[工作原理](https://github.com/sixgodgit/nyx/blob/main/docs/reference.zh-CN.md#how-it-works) · [上下文预算](https://github.com/sixgodgit/nyx/blob/main/docs/context-composition.md)

<a id="voice"></a>

## Conduit GPT-Live 语音

**需要每次都说“调用 Nyx”吗？** 支持自动召回的 GPT-Live 客户端可以直接根据转写发起检索。使用 ChatGPT 订阅登录时，请同时检查服务端和手机端。

1. **Hermes**　确认当前档案的记忆提供方为 `nyx`，并安装兼容的 Conduit notifier。只接入 MCP 无法完成这一步。
2. **Conduit**　在“记忆与委派”中确认使用 Nyx，在 GPT-Live 设置中打开“使用 Hermes 记忆”（Use Hermes memory）。开启后，选中的记忆会发送给语音服务。
3. **重新开始通话**　同一通话内的相邻追问需要 Conduit iOS **2.7.0 build 299** 或更新版本，以及 notifier **0.243.0** 或更新版本。

| 时机 | 记忆如何进入对话 |
| --- | --- |
| 开场 | 兼容宿主可以请求可信画像和待跟进事项。 |
| 说完一句话 | 客户端可用稳定转写发起限时检索。原话和限定条件必须一起放得下，否则整条略过。 |
| 紧接着追问 | 若客户端已将上一轮唯一的可信结果放入发送队列，Nyx 可为支持的简短追问重新读取同一来源。 |
| 改口、挂断或重连 | Nyx 淘汰已知的过时修订。客户端负责检查当前连接、共享权限和最新转写，重连后更换通话 ID。 |

**保存通话时**，配合[notifier 0.318.0 或更新版本](https://github.com/kaishi00/hermes-conduit-notifier/pull/1819) 和兼容的 Hermes 记忆管理器，Nyx 会先核对保存时的通话编号和片段序号。同一片段重试或从会话历史再次导入，都会跳过已写入的记忆，已遗忘的内容也不会因此恢复。换了保存编号会视为另一通电话。只升级 Nyx 时，旧插件的通话结束流程保持原样。

**本地自检**　让 Agent 执行 `nyx voice-check`。它会在临时档案中写入合成事实，检查目标记录是否完整返回、有没有夹带无关记忆。无需 API 密钥。真机延迟与模型实际采用需要单独测量。[测试说明](https://github.com/sixgodgit/nyx/blob/main/docs/voice-check.md)

**模型用上了记忆吗？** 在兼容的 Hermes 聊天中，`/nyx delivery` 分别统计生成、确认发送和确认应用的次数。应用表示包含完整记忆块的请求收到了响应。模型是否采用仍需独立评审，缺少评审时显示未知。GPT-Live 可在下一轮报告上一轮已入队，当前聊天的命令无法查看独立语音通话。[评测方法](https://github.com/sixgodgit/nyx/blob/main/docs/interaction-eval.md)

[七轮回放](https://github.com/sixgodgit/nyx/blob/main/docs/plans/m2-continuous-interaction.md)已用 Conduit 的 Swift 协调器、notifier 接口和 Nyx 验证中英追问、重连与超时。**发送队列是模拟的**。语音模型可能在检索返回前开始回答，真机延迟与模型实际采用率仍待测量。

[开场记忆](https://github.com/sixgodgit/nyx/blob/main/docs/conduit-voice.md) · [通话内召回条件](https://github.com/sixgodgit/nyx/blob/main/docs/bounded-voice-recall.md) · [其他语音模式](https://github.com/sixgodgit/nyx/blob/main/docs/plans/m2-voice-memory.md)

### 让 Pulse 在报告里提起旧兴趣

比如，你以前说过“我对具身智能感兴趣”，最近又聊到“具身智能实验室开放参观了”。配套的 Conduit notifier 可以把这条关联交给 Pulse，供它决定是否在下次报告里提一句。

**默认关闭。** 你可以在单人档案中指定允许关联的主题。Nyx 只提供匹配的主题名和当时的日期。Pulse 所用模型能看到这两项，以及原本就会读取的近期聊天。只升级 Nyx 不会开启该功能。[配置和关闭方法](https://github.com/sixgodgit/nyx/blob/main/docs/pulse-interests.md#中文)

运行 `nyx pulse-check` 即可用临时档案验证 22 个场景，无需手机或模型。另可[对已去标识的报告反馈评分](https://github.com/sixgodgit/nyx/blob/main/docs/pulse-interests.md#离线验收)。

<a id="memory-control"></a>

## 查找、更正和遗忘

| 在哪里用 | 操作 | 命令或工具 |
| --- | --- | --- |
| Hermes 或 MCP | Agent 搜索记忆 | `nyx_search` |
| 独立终端 | 搜索当前独立存储 | `nyx search 铜钥匙` |
| Hermes 终端 | 搜索当前档案、查看原文 | `hermes nyx search 铜钥匙` · `hermes nyx show <id>` |
| Hermes 终端 | 更正记录 | `hermes nyx edit <id> "更正后的原话"` |
| Hermes 终端 | 遗忘、恢复 | `hermes nyx forget <id>` · `hermes nyx restore <id>` |
| Hermes 聊天 | 查看状态、暂停或恢复记录 | `/nyx status` · `/nyx pause` · `/nyx resume` |
| Hermes 聊天 | 隔离上一轮、查看待跟进 | `/nyx forget-last` · `/nyx follow-ups` |

聊天命令需先运行 `hermes plugins enable nyx-commands`，再重启 Hermes。固定使用旧工具名 `sandglass_search` 的 Hermes 工作流可设 `NYX_LEGACY_SEARCH=1` 并重启。

**遗忘后立即停止召回**，默认隔离期为 **30 天**。启用 `auto_purge` 时，Hermes 最多每天清理一次过期记录。永久清除无法撤销。自动清理、手动清理和立即遗忘都不会删除保险箱条目。

<a id="configuration"></a>

## 配置与恢复

运行 `hermes memory setup` 配置当前档案。设置保存在 `$HERMES_HOME/nyx.json`，API 密钥使用 Hermes 的机密配置。

| 设置 | 用途 |
| --- | --- |
| `data_dir` | 默认 `~/.neurobase`。需要隔离的档案应使用不同目录。 |
| `semantic` | `auto`、`local`、`api` 或 `off`，选择嵌入后端。 |
| `embedding_user_agent` | 嵌入 API 的客户端标识，默认 `nyx-memory/<版本号>`。可用 `EMBEDDING_USER_AGENT` 覆盖。 |
| `context_tokens` | 开场快照和当前上下文共用的估算预算，`0` 关闭相关自动上下文钩子。 |
| `response_language` · `lang` | 分别设置首选回答语言和终端界面语言。 |
| `followup_cooldown_hours` | 同一事项在确认应用后默认等待 24 小时再主动提示。可设 0 至 168 小时，0 关闭冷却。手动列表仍可查看冷却中的事项。 |
| `follow_ups` · `auto_purge` | 分别控制待跟进和过期记忆清理。 |

独立运行和 MCP 可用 `NEXSANDBASE_HOME` 指定存储目录。如果安装器报告 `storage_conflict`，请检查这个环境变量和当前档案的 `data_dir` 是否指向不同位置。核对数据所在目录后再预览，无需删除或搬动记录。

[完整参数与环境变量](https://github.com/sixgodgit/nyx/blob/main/docs/reference.zh-CN.md#configuration) · [语言设置](https://github.com/sixgodgit/nyx/blob/main/docs/language-presentation.md)

**安装中断时**，先停止并发安装和配置编辑，保留 `.nyx-installing`。在支持目录锁的 POSIX 系统上，用原档案、相同的保险箱依赖和隔离要求预览恢复。

```bash
uvx --from 'nyx-memory==7.39.0' nyx recover --dry-run --json
```

- `risk=safe` 且 `ok=true` 时，按计划用 `--apply` 替换 `--dry-run`。若没有待处理动作，无需重复执行。
- `confirmation_required` 出现在用 `--rollback <备份目录名>` 预览回滚时，需要明确确认。档案回滚只恢复兼容插件和受管配置，保留共享 Python 包、记忆、保险箱和密钥。
- `blocked` 时保留现场供维护者检查。Windows 和缺少校验记录的旧备份需要人工处理。

排查运行问题时，先用 `hermes nyx status --json` 检查档案和保险箱配置，再用 `hermes nyx doctor` 查看子系统状态。独立安装可用 `nyx status --json` 和 `nyx doctor`。

[安装与回滚指南](https://github.com/sixgodgit/nyx/blob/main/docs/agent-setup.md) · [状态报告](https://github.com/sixgodgit/nyx/blob/main/docs/agent-status.md) · [自检与排障](https://github.com/sixgodgit/nyx/blob/main/docs/reference.zh-CN.md#faq)

<a id="privacy"></a>

## 数据与隐私

基础检索在本地运行。选择本地嵌入时，首次使用会下载模型。使用远程嵌入、抽取、分析或对话模型时，相应的文本可能发送给供应商。媒体处理遵循所选后端的配置。Nyx 无法撤回已发给模型的内容，也无法删除其他系统的日志。

备份或迁移时保留**完整数据目录**。日志保留原始记录，`nyx.db` 保存记录 ID、来源绑定和删除状态。保险箱密钥应与备份分开保管。[存储说明](https://github.com/sixgodgit/nyx/blob/main/docs/reference.zh-CN.md#privacy)

<a id="vault"></a>

### 密钥保险箱

默认过滤器在记录前隐藏能识别的凭证。保险箱需要单独启用，普通升级会保留现有后端和权限。

| 模式 | 谁能接触明文 |
| --- | --- |
| [本地保险箱](https://github.com/sixgodgit/nyx/blob/main/docs/secret-vault.zh-CN.md) | 依照配置的取回策略与确认流程，可向主人交还明文。 |
| [仅模型核验](https://github.com/sixgodgit/nyx/blob/main/docs/plans/vault-agent-access.md#凭证格式核验) | 文件加密后端可启用此策略。Nyx 关闭终端和聊天明文取回，审批后指定模型收到凭证，聊天只显示通过、不通过或无法判断。 |
| [Linux 独立服务](https://github.com/sixgodgit/nyx/blob/main/docs/vault-service.md) | 独立账号保管数据库和密钥。格式核验需要操作员授权和 Hermes 审批，服务没有明文读取命令。 |

**指定的模型供应商会看到用于核验的明文**，主机管理员也在信任范围内。格式核验无法确认凭证是否仍有效。独立服务永久删除前需隔离至少 **7 天**，期满仍需操作员凭回执确认。

管理员可用 `nyx vault-setup` 部署 systemd 服务，或用 `--repair` 按原部署记录补回缺失的服务文件。密钥或数据库丢失时修复会停止。[部署与修复指南](https://github.com/sixgodgit/nyx/blob/main/docs/agent-vault-setup.md)

<a id="benchmark"></a>

## 评测与证据

以下为历史检索评测，衡量相关证据能否进入前几条结果。各数据集的计量单位不同，分数不能直接换算成回答准确率或语音模型采用率。

| 数据集 | 指标 | Nyx | 参照 |
| --- | --- | --- | --- |
| LongMemEval-S，470 道计分题 | 前 5 个结果中至少有一个答案会话 | 0.987 | 会话级检索 |
| LoCoMo，1,536 道计分题 | 标注证据 recall@5 | 0.573 | BM25：0.498 |
| BEAM，10 万–100 万 token 对话 | 标注证据 recall@10 | 0.454 | BM25：0.333 |

[完整测法、版本与复现](https://github.com/sixgodgit/nyx/blob/main/docs/benchmarks.zh-CN.md) · [中英文验收范围](https://github.com/sixgodgit/nyx/blob/main/docs/language-acceptance.md)

<a id="known-limitations"></a>

### 当前边界

Nyx 面向单用户。部分旧版分析和密钥取回路径仍依赖默认存储目录。中英文规则覆盖常见别名和明确更正，隐含偏好、陌生改写、多跳推理和事件排序仍可能出错。历史增长后，Déjà Vu 熟悉度也可能误报。

下一步将验证真机表现和模型实际采用率。[路线与验收记录](https://github.com/sixgodgit/nyx/blob/main/PLAN.md) · [详细局限](https://github.com/sixgodgit/nyx/blob/main/docs/reference.zh-CN.md#known-limitations)

<a id="documentation"></a>

## 文档导航

| 你想了解什么 | 推荐阅读 |
| --- | --- |
| 安装与日常操作 | [参考手册](https://github.com/sixgodgit/nyx/blob/main/docs/reference.zh-CN.md) · [Hermes 指南](https://github.com/sixgodgit/nyx/blob/main/nexsandglass_hermes/README.zh-CN.md) · [Agent 安装](https://github.com/sixgodgit/nyx/blob/main/docs/agent-setup.md) |
| 连续交互 | [工作记忆与语音回放](https://github.com/sixgodgit/nyx/blob/main/docs/plans/m2-continuous-interaction.md) · [通话内召回](https://github.com/sixgodgit/nyx/blob/main/docs/bounded-voice-recall.md) |
| 原始证据与存储 | [召回契约](https://github.com/sixgodgit/nyx/blob/main/docs/recall-contracts.md) · [档案隔离](https://github.com/sixgodgit/nyx/blob/main/docs/store-context.md) · [视图恢复](https://github.com/sixgodgit/nyx/blob/main/docs/projection-readiness.md) |
| 语言与检索 | [适配层](https://github.com/sixgodgit/nyx/blob/main/docs/language-adapters.md) · [时间](https://github.com/sixgodgit/nyx/blob/main/docs/language-time.md) · [召回](https://github.com/sixgodgit/nyx/blob/main/docs/language-recall.md) · [熟悉度](https://github.com/sixgodgit/nyx/blob/main/docs/dejavu.zh-CN.md) |
| 保险箱与发布 | [独立服务](https://github.com/sixgodgit/nyx/blob/main/docs/agent-vault-setup.md) · [评测报告](https://github.com/sixgodgit/nyx/blob/main/docs/benchmarks.zh-CN.md) · [发布流程](https://github.com/sixgodgit/nyx/blob/main/docs/reference.zh-CN.md#releasing) |

## 起源与许可

Nyx 基于 NexLSL 与贡献者于 2026 年 6 月以 MIT 许可创建的 **NexSandglass**。
早期日志、检索、图谱、分析与 MCP 工作仍保留在项目历史中，Python 包名继续沿用 `nexsandglass`。

自 v3.0 起，sixgodgit 维护 Nyx，陆续加入记忆运行时、统一的记录 ID、遗忘隔离区、来源信任、时间事实和 Hermes 集成。
完整提交历史保留在仓库中，感谢 NexLSL 和 NexSandglass 的贡献者。

**MIT** · [许可证](https://github.com/sixgodgit/nyx/blob/main/LICENSE)
· [更新记录](https://github.com/sixgodgit/nyx/blob/main/CHANGELOG.md)
· [反馈问题](https://github.com/sixgodgit/nyx/issues)
