<div align="center">

<h1>Nyx · 夜神</h1>

**给你的 agent 一份持续相伴的记忆。**

记得住 · 找得到 · 信得过 · 忘得掉

[![PyPI](https://img.shields.io/pypi/v/nyx-memory?color=6f42c1)](https://pypi.org/project/nyx-memory/) [![Python](https://img.shields.io/badge/Python-3.10%2B-3776ab?logo=python&logoColor=white)](https://pypi.org/project/nyx-memory/) [![CI](https://github.com/sixgodgit/nyx/actions/workflows/ci.yml/badge.svg?branch=main)](https://github.com/sixgodgit/nyx/actions/workflows/ci.yml) [![License: MIT](https://img.shields.io/badge/License-MIT-2ea44f)](https://github.com/sixgodgit/nyx/blob/main/LICENSE)

[English](https://github.com/sixgodgit/nyx/blob/main/README.md) · **简体中文**

[快速开始](#quick-start) · [核心能力](#capabilities) · [配置](#configuration) · [评测](#benchmark) · [文档导航](#documentation)

</div>

Nyx 是面向个人 agent 的**本地、单用户长期记忆层**，可以接入
[Hermes](https://github.com/NousResearch/hermes-agent)、MCP 客户端或你自己的 Python 程序。
它保留带来源的记录，按需找回有日期的证据，并追踪事实和偏好的变化。
默认安装**零运行时依赖**，记录记忆不需要大模型或 API key。

> **当前版本：[7.34.0](https://github.com/sixgodgit/nyx/releases/tag/v7.34.0)。**
> 语音召回收到新版转写或 Hermes 会话切换通知后，会丢弃仍在处理的旧结果。
> 安装中断时，先用 `nyx recover --dry-run --json` 检查。档案回滚会保留记忆、保险箱条目和共享 Python 环境。
> Hermes 和 MCP 现在使用 `nyx_search` 搜索记忆。独立运行时用 `nyx search 花生`，查询 Hermes 档案时用 `hermes nyx search 花生`。
> [搜索兼容说明](https://github.com/sixgodgit/nyx/blob/main/docs/reference.zh-CN.md#mcp-工具) · [自动部署保险箱](https://github.com/sixgodgit/nyx/blob/main/docs/agent-vault-setup.md) · [安装与恢复](https://github.com/sixgodgit/nyx/blob/main/docs/agent-setup.md)

<a id="quick-start"></a>

## 快速开始

按你的 agent 运行方式选择一种接入。PyPI 包名是 **`nyx-memory`**，Python 导入名是 **`nexsandglass`**。
需要 Python 3.10+。

### Hermes

**让 Agent 安装或升级**。在当前 Hermes 档案下用 uvx 预览，检查通过后再应用。

```bash
uvx --from 'nyx-memory==7.34.0' nyx setup --dry-run --json
uvx --from 'nyx-memory==7.34.0' nyx setup --apply --json
```

已有记忆、保险箱和数据目录保持原样。应用成功后按提示重启 Hermes。

**手动安装**

```bash
hermes plugins install sixgodgit/nyx/hermes-plugin --enable
hermes config set memory.provider nyx
hermes gateway restart
```

如果使用终端会话，重启 Hermes 即可。插件会把 Nyx 安装进 Hermes 自己的 Python 环境；
标准文本 agent 的钩子会自动记录对话、召回上下文。

需要聊天控制命令或导入旧对话时，再启用：

```bash
hermes plugins enable nyx-commands
hermes nyx import
```

导入命令会先列出会话，确认后才导入。要启用语义检索，将安装路径中的 `hermes-plugin`
换成 `hermes-plugin-vector`；首次使用会下载本地模型。

[Hermes 完整指南](https://github.com/sixgodgit/nyx/blob/main/nexsandglass_hermes/README.zh-CN.md)
· [旧版 Hermes 安装方式](https://github.com/sixgodgit/nyx/blob/main/docs/reference.zh-CN.md#installation)

### MCP 客户端

```bash
python -m pip install nyx-memory
claude mcp add nyx -- python -m nexsandglass.interfaces.sandglass_mcp
```

Claude Desktop 或其他 MCP 客户端，在配置文件中加入：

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

这里的 `python` 应指向已安装 Nyx 的环境。MCP 提供工具，具体何时调用由客户端决定。
[查看工具表](https://github.com/sixgodgit/nyx/blob/main/docs/reference.zh-CN.md#mcp-tools)。

### Python

```bash
python -m pip install nyx-memory
```

```python
from nexsandglass.runtime import StoreContext, observe, recall

with StoreContext("./nyx-data").bind():
    observe("我的猫叫米索。", source="user")
    print(recall("我的猫叫什么？").text)
```

`StoreContext` 将核心操作绑定到明确的本地目录。需要证据 ID、请求关联和完整条目的上下文预算时，
可继续阅读[结构化召回 API](https://github.com/sixgodgit/nyx/blob/main/docs/recall-contracts.md)。

<a id="capabilities"></a>

## Nyx 带来的能力

| 能力 | 能为 agent 提供什么 |
| --- | --- |
| **认得你** | 在受支持的 Hermes 上下文钩子中，提供主人亲口说过的偏好、健康、家人和长期要求。 |
| **找回证据** | 全文、倒排、TF-IDF、实体与有界中英文别名检索，按需增加语义通道；保留日期和来源。 |
| **记住变化** | 区分「何时为真」与「何时得知」，保留否定与受支持的偏好更正。 |
| **适时跟进** | 能识别且带日期的计划，可在临近发生、或发生后尚无结果时进入上下文；是否开口由 agent 决定。 |
| **区分来源** | 写入时绑定信任，未经证实的来源带标注；语言元数据不能提供授权。 |
| **可恢复遗忘** | 进隔离区后立即退出召回；保留期内可以还原，永久清除不可逆。 |
| **感知熟悉度** | Déjà Vu 帮助区分陌生查询与值得继续查找的痕迹；保留其误报限制。 |

### 每段上下文都有来路

1. **记录**：保存过滤后的原始内容、ID、来源与观察时间。
2. **建立视图**：生成画像、待跟进和检索索引，保留与来源记录的关联。
3. **召回与检查**：检查证据是否仍有效、相关、可信，以及是否已被遗忘。
4. **组织上下文**：按共同估算预算纳入完整证据条目，计入日期、来源标签和标题。

生成结果带有不含正文的追踪信息；宿主未确认时，发送与模型实际利用仍记为未知。
[工作原理与模块说明](https://github.com/sixgodgit/nyx/blob/main/docs/reference.zh-CN.md#how-it-works)。

### Hermes Conduit 语音

Nyx 可以通过 `voice_prompt_block()` 和兼容的 Conduit notifier，提供可信画像与待跟进事项。
需要在 Hermes 中选择 Nyx 记忆提供方，并开启客户端的记忆共享选项。

Conduit iOS 2.7.0 build 299 及以上配合 notifier 0.243.0 及以上时，GPT-Live 可在同一通话内续接上一轮已入队的一条可信记忆。
请在 Conduit 开启 Hermes 记忆，并在 Hermes 选择 Nyx。
[语音接入说明](https://github.com/sixgodgit/nyx/blob/main/docs/conduit-voice.md)
· [模型与客户端能力对照](https://github.com/sixgodgit/nyx/blob/main/docs/plans/m2-voice-memory.md)。

<a id="memory-control"></a>

## 记忆由你掌控

启用 `nyx-commands` 后，以下控制由 Hermes 执行，不需要让模型代管数据：

| 操作 | 命令 |
| --- | --- |
| 查看记录状态 | `/nyx status` |
| 暂停或恢复自动记录 | `/nyx pause` · `/nyx resume` |
| 将当前聊天的上一轮放入隔离区 | `/nyx forget-last` |
| 查看或关闭待跟进 | `/nyx follow-ups` · `/nyx follow-ups off` |
| 搜索、查看原文 | `hermes nyx search 米索` · `hermes nyx show <id>` |
| 更正、遗忘或恢复记录 | `hermes nyx edit <id> "更正后的原话"` · `hermes nyx forget <id>` · `hermes nyx restore <id>` |

隔离区默认保留 **30 天**。启用 `auto_purge` 时，Hermes 最多每天自动清理一次过期条目。
备份应保存完整数据目录；永久清除后无法撤销。

图片、录音和视频也可以通过 `hermes nyx media` 登记。理解文件内容需要配置后端；
默认不附带理解模型，也尚未自动接入聊天媒体采集。
[操作、媒体与排障说明](https://github.com/sixgodgit/nyx/blob/main/docs/reference.zh-CN.md#faq)。

<a id="configuration"></a>

## 配置

从 `hermes memory setup` 开始。Hermes 的每个档案将设置保存在 `$HERMES_HOME/nyx.json`，
API 密钥保存在 `.env`。

| 设置 | 用途 |
| --- | --- |
| `data_dir` | 当前档案的记忆目录，默认为 `~/.neurobase`。 |
| `semantic` | `auto`、`local`、`api` 或 `off`，选择是否使用嵌入及其后端。 |
| `context_tokens` | Nyx 已返回的常驻快照与当前钩子共用的估算预算；`0` 关闭这些自动上下文钩子。 |
| `response_language` | 明确的首选回答语言，与输入语言、界面文字独立。 |
| `lang` | 终端和设置界面语言：`auto`、`en` 或 `zh`。 |
| `follow_ups` · `auto_purge` | 控制待跟进上下文，以及隔离区过期条目的自动清理。 |

独立 Python／MCP 使用时，对应的环境选项包括 `NEXSANDBASE_HOME`、`NYX_EMBED`、
`NYX_CONTEXT_TOKENS`、`NYX_RESPONSE_LANGUAGE` 和 `NYX_LANG`。

安装或升级前，先让 Agent 执行 `hermes nyx status --json`。独立环境用 `python -m nexsandglass status --json`。
预检不打开本地数据库。要确认真实召回效果，还需要在宿主内验证。

```bash
hermes nyx doctor
# 独立安装：
python -m nexsandglass.doctor
```

自检会报告各子系统的状态和降级路径；自检通过不代表模型回答质量已经得到验证。
[完整选项与默认值](https://github.com/sixgodgit/nyx/blob/main/docs/reference.zh-CN.md#configuration)
· [语言设置](https://github.com/sixgodgit/nyx/blob/main/docs/language-presentation.md)。

<a id="privacy"></a>

## 数据与隐私

记忆保存在本地目录中。日志保留原始记录及行地址兼容，`nyx.db` 保存 canonical ID、来源绑定和墓碑。
**备份与迁移应保留完整存储**；单独一份日志不能替代数据库中的身份和生命周期元数据。

默认安装不发起对外请求。可选能力的数据路径如下：

| 选项 | 联网行为 |
| --- | --- |
| 本地嵌入模型 | 首次下载模型，推理在本地执行。 |
| 嵌入或抽取 API | 将相关文本发送给你配置的服务提供方。 |
| L3 大模型分析 | 主动启用后，将相关记忆片段发送给配置的模型服务。 |
| 自定义媒体后端 | 遵循你配置的本地命令或后端行为。 |

默认密钥过滤器会在 Nyx 存储前隐去可识别的凭据；可选的加密保险箱支持受控取回。
宿主自己的日志、以及已经发给模型的内容，不属于 Nyx 能清除的范围。
[存储与隐私参考](https://github.com/sixgodgit/nyx/blob/main/docs/reference.zh-CN.md#privacy)
· [保险箱设计](https://github.com/sixgodgit/nyx/blob/main/docs/secret-vault.zh-CN.md)。

<a id="benchmark"></a>

## 评测与证据

以下是**已发布的历史检索结果**，不是本次 7.26 的新评测，也不是端到端回答准确率。
原版本、语义配置、排除项和复现命令均保留在完整报告中。

| 数据集 | 指标 | Nyx | 参照 |
| --- | --- | --- | --- |
| LongMemEval-S，470 道计分题 | 前 5 个结果中至少有一个答案会话 | 0.987 | 会话级检索 |
| LoCoMo，1,536 道计分题 | 标注证据 recall@5 | 0.573 | BM25：0.498 |
| BEAM，10 万–100 万 token 对话 | 标注证据 recall@10 | 0.454 | BM25：0.333 |

三个数据集的计量单位和设置不同；检索分数也不能与其他项目的「大模型作答＋裁判」分数直接比较。
Nyx 另有个人场景、小模型 PersonaMem 实验、失败案例和有界语言回归记录。

[完整测法、结果与复现](https://github.com/sixgodgit/nyx/blob/main/docs/benchmarks.zh-CN.md)
· [7.26 语言检查及限制](https://github.com/sixgodgit/nyx/blob/main/docs/language-recall.md)。

<a id="known-limitations"></a>

## 当前范围与后续方向

- **面向单用户。** 可信宿主可用 `StoreContext` 绑定不同的核心存储；部分旧 L3 和密钥取回路径仍要求默认根。
- **语言规则有边界。** 已知中英文别名和受支持的更正不要求嵌入模型；未知改写、隐含偏好和模糊主体仍可能漏识别。
- **语义能力取决于后端。** 本地与 API 嵌入均为可选；模型缺失或未就绪时明确报告降级。
- **实际表现取决于宿主。** 生成上下文不能证明 agent 收到、使用、遵循回答语言，或做出了恰当跟进。
- **长上下文仍有弱项。** 多跳、总结和事件排序存在已记录的不足；历史增长也可能让 Déjà Vu 产生熟悉度误报。

M1 和 [LANG-06 限定范围验收](docs/language-acceptance.md) 已随早期版本发布。7.27.0 加入 M2 工作记忆与 GPT-Live 相邻轮续接。真机延迟与模型实际采用率仍待验收。
[路线与验收记录](https://github.com/sixgodgit/nyx/blob/main/PLAN.md)
· [详细局限](https://github.com/sixgodgit/nyx/blob/main/docs/reference.zh-CN.md#known-limitations)。

<a id="documentation"></a>

## 文档导航

| 你想了解… | 从这里开始 |
| --- | --- |
| 完整安装、参数、工具和常见问题 | [参考手册](https://github.com/sixgodgit/nyx/blob/main/docs/reference.zh-CN.md) |
| Hermes 安装和日常命令 | [Hermes 提供方指南](https://github.com/sixgodgit/nyx/blob/main/nexsandglass_hermes/README.zh-CN.md) |
| 原始证据与结构化召回 | [召回契约](https://github.com/sixgodgit/nyx/blob/main/docs/recall-contracts.md) · [上下文预算](https://github.com/sixgodgit/nyx/blob/main/docs/context-composition.md) |
| 核心档案隔离与视图恢复 | [StoreContext](https://github.com/sixgodgit/nyx/blob/main/docs/store-context.md) · [持久恢复](https://github.com/sixgodgit/nyx/blob/main/docs/projection-readiness.md) |
| 中英文规则与呈现 | [适配层](https://github.com/sixgodgit/nyx/blob/main/docs/language-adapters.md) · [时间](https://github.com/sixgodgit/nyx/blob/main/docs/language-time.md) · [召回](https://github.com/sixgodgit/nyx/blob/main/docs/language-recall.md) · [呈现](https://github.com/sixgodgit/nyx/blob/main/docs/language-presentation.md) |
| 熟悉度与密钥 | [Déjà Vu](https://github.com/sixgodgit/nyx/blob/main/docs/dejavu.zh-CN.md) · [密钥保险箱](https://github.com/sixgodgit/nyx/blob/main/docs/secret-vault.zh-CN.md) |
| 测量方法或维护者流程 | [评测报告](https://github.com/sixgodgit/nyx/blob/main/docs/benchmarks.zh-CN.md) · [发布流程](https://github.com/sixgodgit/nyx/blob/main/docs/reference.zh-CN.md#releasing) |

<a id="mcp-tools"></a>

**MCP 工具索引：** [完整工具表](https://github.com/sixgodgit/nyx/blob/main/docs/reference.zh-CN.md#mcp-tools)
包括搜索、原文读取、反馈、导入导出与隔离区行为。

## 起源与许可

Nyx 基于 NexLSL 与贡献者于 2026 年 6 月以 MIT 许可创建的 **NexSandglass**。
早期日志、检索、图谱、分析与 MCP 工作仍保留在项目历史中，Python 包名继续沿用 `nexsandglass`。

自 v3.0 起由 sixgodgit 维护，陆续加入记忆 runtime、ID 中枢、遗忘隔离区、来源信任、时间事实、Hermes 提供方等能力。
完整提交历史保留在仓库中，感谢 NexLSL 和 NexSandglass 的贡献者。

**MIT** · [许可证](https://github.com/sixgodgit/nyx/blob/main/LICENSE)
· [更新记录](https://github.com/sixgodgit/nyx/blob/main/CHANGELOG.md)
· [反馈问题](https://github.com/sixgodgit/nyx/issues)
