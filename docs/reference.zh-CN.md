# Nyx 参考手册

[返回首页](../README.zh-CN.md) · [English](reference.md)

完整安装选项、参数、工具与排障说明。历史测量保留原版本与限制；当前发布与进度见 [PLAN.md](../PLAN.md)。

[接入方式](#installation) · [安装与升级](#install-options) · [工作原理](#how-it-works) · [模块与能力](#features) · [Déjà Vu](#dejavu) · [完整配置](#configuration) · [MCP 工具](#mcp-tools) · [数据与隐私](#privacy) · [常见问题](#faq) · [已知局限](#known-limitations) · [历史能力验证](#historical-checks) · [版本变更摘录](#release-history) · [维护者发布流程](#releasing)

<a id="installation"></a>

## 接入方式

### Hermes（推荐）

```bash
hermes plugins install sixgodgit/nyx/hermes-plugin --enable
hermes config set memory.provider nyx
```

重启 Hermes（网关：`hermes gateway restart`）就好。只用到 `hermes` 命令，不需要先在系统 Python 里装任何东西：
Hermes 把插件放进 `~/.hermes/plugins/nyx/`，再把它声明的依赖 nyx-memory 装进**它自己的**环境（`hermes update` 之后会重新装上）。
要语义检索（同义改写、跨语言也找得到；首次运行下载约 470MB 模型）就装 `sixgodgit/nyx/hermes-plugin-vector`。
[密钥保险箱](https://github.com/sixgodgit/nyx/blob/main/docs/secret-vault.zh-CN.md)：再 `hermes plugins enable nyx-reveal`，在 `hermes memory setup` 里把 `vault` 设成 `on`。

两个可选步骤（v7.20.0）：

```bash
hermes plugins enable nyx-commands    # 任何聊天里都能用 /nyx status · pause · resume · forget-last · follow-ups
hermes nyx import                     # 把以前在 Hermes 里的对话导进来（先列出来，问过你再导）
```

<details>
<summary>老版本 Hermes（<code>hermes plugins install --help</code> 里没有 <code>--no-deps</code>，比如 PyPI 上的 hermes-agent 0.19.x）</summary>

老版本不会装插件声明的依赖，也不认 pip 入口点。把 nyx-memory 装进 Hermes 所在的 Python，再放入口文件：

```bash
pip install nyx-memory                       # 和 Hermes 同一个 Python
python3 -m nexsandglass_hermes install       # 也认新版：新版上它就是替你跑上面那两条命令
```

`install` 会从 `hermes` 命令找到 Hermes 用的 Python（包括 `#!/bin/sh` 包装脚本），缺 nyx-memory 就装进去，
在 `plugins/nyx/` 放入口文件，设 `memory.provider: nyx`，最后用 Hermes 自己的加载器加载一次确认。`--check` 只检查不改。
</details>

之后每轮对话自动记忆、自动召回；agent 还多了 `nyx_search`（带日期，可限定日期范围）、`nyx_read`（看一条的全文和前后几句）、`nyx_belief`（现在 / 当时信什么）、`nyx_forget` / `nyx_restore`（遗忘与还原）、`nyx_health`（自检）等工具。终端里：
`hermes nyx search 花生 --since 2026-03`、`hermes nyx show <编号>`、`hermes nyx forget / restore / edit <编号>`、`hermes nyx doctor` 等。完整说明见 [`nexsandglass_hermes/README.zh-CN.md`](https://github.com/sixgodgit/nyx/blob/main/nexsandglass_hermes/README.zh-CN.md)。

### MCP（Claude Desktop / Claude Code / 任意 MCP 客户端）

```bash
pip install nyx-memory
claude mcp add nyx -- python3 -m nexsandglass.interfaces.sandglass_mcp     # Claude Code
```

其他客户端在配置文件里加：

```json
{ "mcpServers": { "nyx": { "command": "python3", "args": ["-m", "nexsandglass.interfaces.sandglass_mcp"] } } }
```

27 个工具，见 [MCP 工具](#mcp-tools)。

### Python

```python
from nexsandglass.runtime import observe, recall, forget, restore

observe("我上个月从杭州搬到了上海", source="user")   # source="user" = 主人亲口说的
print(recall("我现在住哪").text)                       # → user lives in 上海 (since 2026-09-01)

r = forget({"contains": "搬到了上海", "dry_run": True})  # 先预览
r = forget({"contains": "搬到了上海"})                 # 进隔离区：召回立刻读不到
print(r["recoverable"], r["purge_after"])             # True 2026-11-04 …
restore(r["preview"][0]["mem_id"])                     # 隔离期内原样还原
```

装完运行 `python3 -m nexsandglass.doctor`，全部 ✅ 就说明一切正常。

<a id="install-options"></a>

## 安装与升级

| 方式 | 命令 | 说明 |
|---|---|---|
| pip | `pip install nyx-memory` | 零运行时依赖；Hermes 插件与 MCP 服务都在里面 |
| pip + 语义检索 | `pip install "nyx-memory[vector]"` | 装 sentence-transformers；首次运行把模型（约 470MB）下载到 `~/.cache/nexsandglass/models` |
| 从源码 | `./install.sh [--vector]`（Windows：`install.bat [--vector]`） | 检查 Python 版本、安装、提示清理旧版留下的插件文件 |
| Docker | `docker build -t nyx-memory .` | MCP 服务走 stdio：在 MCP 客户端里配置 `docker run -i --rm -v nyx-data:/data nyx-memory`；加语义检索用 `--build-arg EXTRAS="[vector]"` |

包名 `nyx-memory`（PyPI），Python 模块名 `nexsandglass`。需要 Python 3.10+。

**从旧版本升级**：`pip install -U nyx-memory`（用了语义检索就是 `"nyx-memory[vector]"`），重启 Hermes，再跑一次 `doctor`。
- 第一次启动会在后台给全部历史记忆补向量（本地 CPU 模型几千条约几十分钟），期间语义召回逐步变全，`doctor` 显示「正在回填」
- 用 v3.x 的 `install.sh` 装过的机器：删掉 `~/.hermes/plugins/memory/nexsandglass` 与 `~/.hermes/plugins/sandglass`。
  那是旧的复制式插件，留着会和现在的插件同时生效，同一句话可能被记两遍

<a id="how-it-works"></a>

## 工作原理

**默认写入路径**（标准钩子启用时；可选 LLM 抽取另行配置）

1. 原话追加到 `sandglass.txt`，拿到唯一编号 `mem_id` —— 日志保留原话与行地址兼容，`nyx.db` 保存 canonical ID、来源绑定和墓碑；备份时需要保留完整存储
2. 绑定来源与信任：主人亲口说的 / 机器人 / 群里其他人 / 外部内容，写入时定下，之后改正文也改不了
3. 晋升门：值得记的进入加工层（事实、图谱、engram）；闲聊、验证码不晋升（原话仍在日志里，照样搜得到）
4. 话语理解：「2 月 25 号就换成吉利了」→（user, 车, 吉利, 自 2 月 25 日起, 至今仍真），写成双时态事实；旧事实不被覆盖，而是记下「到何时为止」。很早以前说的、现在才写进来的话（导入的旧对话、改正的一条）只补成历史，不会盖过后来知道的（v7.20.0）
5. 全文、倒排、（可选）语义索引增量更新

**每个会话**（系统提示，v7.19.0）

用户说过的关于自己的事，用原话、新的在前：对 agent 的长期要求（「以后用中文、别用 emoji」）、饮食和健康（过敏、吃素）、
家人伴侣宠物、住在哪做什么、喜欢和讨厌什么。按规则从主人自己的消息里挑（不调大模型），被遗忘的立刻消失。
问「今晚吃什么」和「我对花生过敏」一个词都对不上，靠的就是这一段。之后对同一件事说了新的 —— 回复语言、emoji、长短、怎么称呼、吃不吃肉、喝酒、咖啡、过敏、住哪、做什么工作、喜不喜欢某样东西 —— 新说法顶替旧说法（v7.22.0）；只去掉改了的那部分（「以后用中文，不要用 emoji」之后说「以后用英文」，「不要用 emoji」还在），被顶替的话列在最后的「Changed since」里，带改口的日期。

**待跟进**（v7.23.0）。用户说过的、有日子的事 —— 面试、考试、体检复查或手术、出差旅行、搬家、截止或汇报、婚礼生日、比赛演出 ——
在该提的时候列在画像后面：事前两天里（`Coming up on Tue 2026-10-13: [2026-10-07] 下周二要去医院体检…`），以及事后十天里、
之后没人再提过的（`Was on Wed 2026-10-07; nothing said about it since: …`），最多三件，离今天近的在前。再加一句给模型的分寸：
合适的时候可以问一件、或者祝一句顺利；一次就好，不打断正事。日子按说这句话的那天换算（「下周三」「13号」「10月8号」
「next Wednesday」「in two days」）；假设（「如果下周有面试…」）、否定、别人的事、已经过去的不算。说了结果或者助手已经问过、
取消了，就不再列；改期的按新日子算。和画像一样：只看主人自己的话，不调大模型，忘掉那句话这一项也跟着没了。
没有这一段时，新对话第一句是「你好」，模型面前就没有上周那场面试：召回是拿当前这句话去找，Hermes 对 hi / ok / thanks
干脆不召回。

**召回**（每一轮对话之前，本地完成）

1. 全文（FTS5）、倒排、TF-IDF、实体、（可选）语义向量多路检索
2. 融合排序：字面完整命中在前，语义作为辅助（权重减半、只认明显高于背景的命中）；超过 300 字的记忆按长度打折，长回复挤不掉说了事实的那条短消息
3. 补上当前信念（「user lives in 上海 (since 2026-09-01)」）；家人朋友的事记在他们自己名下（「user's mother lives in 青岛」）
4. 信任门：来源被污染的不出库，未经证实的带标注、不能当规则
5. 相关门：检查实词、7.26 支持的类型别名和可用的语义证据；功能词匹配本身不能放行，也不会绕过信任、来源绑定与删除检查
6. 带日期注入 agent：默认最多 12 条；问「一共几次 / 隔了多久 / 哪个先 / 之前之后」时最多 20 条

<a id="features"></a>

## 模块与能力

| 能力 | 模块 | 说明 |
|---|---|---|
| 核心召回契约 | `runtime/contracts.py`、`runtime/composition.py` | 不可变请求、证据关联、完整条目及共享估算预算 |
| 核心档案绑定 | `core/store_context.py` | 宿主绑定根、线程与缓存隔离；旧模块边界见专门文档 |
| 画像与待跟进恢复 | `core/projection_jobs.py` | 持久任务、checkpoint、水位与租约 fencing |
| 中英文适配与呈现 | `language/`、`runtime/presentation.py` | 有界规则/别名、时间框架及可选呈现，保留原文、来源和 ID |
| 🆔 **原文日志 + ID 中枢** | `core/memid.py`、`core/sandglass_log.py` | 每条记忆一个 `mem_id` 与行号跨度；墓碑阻止已删记忆在重建时复活 |
| 🔍 **多路检索** | `core/search_router.py`、`core/semantic.py` | FTS5 / 倒排 / TF-IDF / 影子沙 + 可选语义（本地多语言模型或 OpenAI 兼容 API），RRF 融合 |
| 🪪 **常驻画像** | `core/profile.py` | 用户亲口说的关于自己的事（对 agent 的要求、饮食健康、家人、住处工作、喜好）每个会话都在系统提示里；只收主人的、来源可信的，跟着遗忘走（v7.19.0）；同一件事后来说法改了，新的顶替旧的（v7.22.0） |
| 🚪 **相关门** | `core/relevance.py` | 注入前：只靠虚词和问题撞上的不注入；什么都不相关就一条都不注入（v7.19.0） |
| 🕰️ **双时态事实** | `engram/loops/temporal_fact.py`、`core/understand.py` | `as_of` 问世界、`known_at` 问当时的信念、`belief_timeline` 问看法怎么变的；假设的时间不冒充陈述的时间 |
| 🛡️ **来源信任** | `core/provenance.py` | trusted / unverified / tainted；只有主人亲口说的能成为规则（防 OWASP ASI06 记忆投毒） |
| 🕯️ **遗忘隔离区** | `core/quarantine.py`、`core/erasure.py` | 两段式遗忘：隔离 → 还原或到期擦除；擦除贯通日志、索引、图谱、向量，可独立验收 |
| 🔑 **密钥不进记忆** | `core/secret_filter.py`、`scrub.py` | 写入前隐去 token / API key / 私钥 / 连接串 / 密码；已经存下的用 `scrub` 原地隐去，按原始字节复查 |
| 🔐 **密钥保险箱**（可选） | `core/secret_vault.py`、`vault.py` | 隐去的原文加密存起来，主人要时经人工确认交还；直达取回时模型只拿到句柄、看不到原文（真实 Hermes 实测） |
| 🩺 **自检** | `doctor.py` | 中枢与日志一致性、各索引、遗忘完整性、隔离区到期、规则投毒，逐项给出原因 |
| 🧯 **体检与修复** | `repair.py`、`core/forensics.py` | 中枢对不上日志时按内容逐条核对：补缺失、挪错位、认回被覆盖的记忆、撤下合成记录及其派生「事实」；先备份，不改日志 |
| 🔌 **Hermes 记忆提供器** | `nexsandglass_hermes/`、`core/memory_provider.py` | 按 Hermes 的 `MemoryProvider` 接口实现；`hermes plugins install sixgodgit/nyx/hermes-plugin --enable` 装进 Hermes |
| 📅 **待跟进** | `core/followups.py` | 用户说过快要发生的事（面试、考试、复查、出差、婚礼、截止…）在事前两天、以及没说结果的事后十天放进系统提示；日子按说的那天换算；取消、改期、说过结果的自动撤掉（v7.23.0） |
| ⏸️ **聊天里的 `/nyx`** | `nexsandglass_hermes_commands/`、`core/recording.py` | `status`、`pause` / `resume`（暂停 / 恢复记录，召回照常）、`forget-last [N]`（把这个聊天最近几轮送进隔离区，回显给你核对）、`follow-ups [on|off]`（看模型现在看到的待跟进，打开或关掉；v7.23.0）。在 Hermes 里直接执行，不经过模型；群聊里只有主人能改（v7.20.0） |
| 🗂️ **查找和改正** | `memory_cli.py`、`core/lookup.py` | `hermes nyx search`（`--since` / `--until` 限定日期）、`show`（全文和前后几句）、`forget`（`--now` 当场擦掉）、`restore`、`edit`（改正后的话替换旧的，日期不变）；agent 的 `nyx_search` / `nyx_read` 用同一套代码（v7.20.0） |
| 🖼️ **图片、声音、视频**（框架） | `media/` | `hermes nyx media add 照片.jpg --note "…"`：文件按内容哈希保存，附言算你说的；理解后端得出的文字（看图描述、语音转写、视频描述）变成普通的、搜得到的记忆，日期是拍摄 / 录制时间，标成推断。默认没有后端 —— 接本机程序（whisper.cpp、llama.cpp 视觉模型）或 pip 插件，再用 `understand --pending` 给以前登记的补上。遗忘时记录进隔离区，清理时文件一起删（v7.21.0） |
| 📥 **从 Hermes 导入** | `history_import.py` | 只读打开当前 profile 的 Hermes 会话库，把你自己的对话（本机和私聊；不含群聊、子 agent、定时任务）按原来的时间导进来；Nyx 已有的跳过；可以断点续导（v7.20.0） |
| 🔌 **MCP 服务** | `interfaces/sandglass_mcp.py` | stdio，纯标准库，27 个工具 |
| 👻 **Déjà Vu** | `dejavu/`（独立子包） | 分清「没聊过」和「聊过但找不到」，见下一节 |
| 🕸️ **知识图谱** | `features/weavethread.py` | 实体关系三元组 + 类型化关系（belongs_to / evolved_from / contradicts …）+ PPR 图增强 |

<details>
<summary><b>更多模块</b>（记忆加工、梦境、画像、可视化…）</summary>

| 能力 | 模块 | 说明 |
|---|---|---|
| 🧬 记忆加工 | `engram/` | Tulving 四类记忆 + Ebbinghaus 衰减；semantic 覆盖 / emotional 强化 / procedural 去重 / episodic 直插 |
| 🌱 候选晋升 | `runtime/promotion.py` | 「什么值得记住」：Observation → Extract → Score → Type → Promote / Session / Drop |
| 🧭 意图召回 | `runtime/intent.py` | MemoryIntent：实体 / 时间 / 领域 / 关系感知排序 |
| 📦 记忆 Bundle | `runtime/bundle.py` | 10 个槽位的 system prompt 组装，按「相关度 / token 成本」取舍 |
| 🌙 梦境与巩固 | `engram/dream_pipeline.py`、`runtime/consolidation.py` | 浅睡总结 → 深睡内化 → 灵感联结；所有变更先成提案、过校验，可快照回滚 |
| 🔄 记忆自我演化 | `engram/evolve.py`、`engram/loops/` | 事实↔图谱、梦境↔加工、画像↔上下文、召回↔重要性四个闭环 |
| 📊 情绪与画像 | `core/emotion_vocab.py`、`l3/` | 状态追踪、偏移率、回音折、待办 |
| 🧩 技能蒸馏 | `features/skill_distiller.py` | 反复出现的工作流 → 可复用的 skill 草案 |
| 🤖 LLM 图谱抽取 | `core/llm_extract.py` | 可选的 LLM 知识图谱补充抽取与实体归一化（失败降级为规则） |
| 📚 记忆书 NyxBook | `nyx-web/`、`nyx_server.py` | 可视化浏览、写日记、盖章（FastAPI + Vue3，可选） |

开发历程（Phase 0–7 的设计与取舍）见 [`CHANGELOG.md`](https://github.com/sixgodgit/nyx/blob/main/CHANGELOG.md) 与 [`docs/`](https://github.com/sixgodgit/nyx/tree/main/docs)。
</details>

<a id="dejavu"></a>

## Déjà Vu

用户说「我们聊过的那家川菜馆」，检索返回空 —— 是真没聊过，还是当时的说法和现在不一样？
所有主流检索器在这两种情况下返回的是同一个东西：空。

| | 向量检索 | BM25 / FTS | **Nyx Déjà Vu** |
|---|---|---|---|
| 没发生过 | top-k 非空但全是噪音 | 0 命中 | **陌生**（明确信号） |
| 发生过但找不到 | top-k 非空但全是噪音 | 0 命中 | **熟悉 + 找回痕迹** |

```python
from nexsandglass.dejavu import DejaVu      # 零依赖，stdlib + sqlite3

dv = DejaVu("./my_memory")
dv.imprint("msg-1", "上周三和张老板聊了川菜馆的事")
dv.sense("我们聊过的那家川菜馆")   # -> 熟悉 0.67，见过「川菜」「菜馆」（普通检索在这里返回空）
dv.sense("上次说的那篇量子计算论文")  # -> 陌生 0.0
dv.hunt("川菜馆")                 # -> [Phantom(token='川菜', refs=['msg-1'], ...), ...]
```

两层结构：**Veil**（Bloom Filter，128 KiB）回答「这个词见过没有」，**Mist**（SQLite）记录它何时、何地、几次出现过。
如实说明：它不提高召回率，只把 miss 分成两类 —— **分类有效，寻回有限**。常用词不算 token，不会让一个问题变得「熟悉」：英文的 the、about、talked……（v7.16.1），中文的我们、聊过和「的那」这类碎片（v7.16.2）；记得久了普通实词也都见过，所以要看见过的是哪个词 —— 少见的名字是强证据，普通名词是弱证据。
实测见 [`benchmarks/dejavu_bench.py`](https://github.com/sixgodgit/nyx/blob/main/benchmarks/dejavu_bench.py)，设计取舍见 [`docs/dejavu.zh-CN.md`](https://github.com/sixgodgit/nyx/blob/main/docs/dejavu.zh-CN.md)。

<a id="configuration"></a>

## 完整配置

**自检**：`python3 -m nexsandglass.doctor`（Hermes 里是 `hermes nyx doctor`；`--json` 机读；有项目失败时退出码 1）。升级后、或者觉得「记得不对」时先跑它。

**Hermes 用户**：`hermes memory setup` 写入 `$HERMES_HOME/nyx.json`（`data_dir`、`prefetch_tokens`、
语义检索的 `semantic` / `embedding_model` / `embedding_api_url` / `embedding_user_agent` / `embedding_api_key`；密钥只进 `.env`），
键见 [`nexsandglass_hermes/README.zh-CN.md`](https://github.com/sixgodgit/nyx/blob/main/nexsandglass_hermes/README.zh-CN.md)。

**环境变量**（所有入口通用；Hermes 下环境变量优先于 `nyx.json`）：

| 变量 | 默认 | 作用 |
|---|---|---|
| `NEXSANDBASE_HOME` | `~/.neurobase` | 记忆数据目录 |
| `NYX_LANG` | `auto` | 给人看的输出（终端命令、`hermes memory setup`、安装）用什么语言：`en` / `zh`；`auto` = 系统语言是中文就用中文。Hermes 里是 `lang`。`lang` 不决定模型回答语言；显式 `response_language` 可选择中英文上下文框架，工具事实字段和原始证据保持不变 |
| `NYX_CONTEXT_TOKENS` | 常驻预算 + prefetch 预算 | Hermes 共同估算上下文预算；`0` 关闭自动上下文钩子，显式工具不因此获得新权限 |
| `NYX_RESPONSE_LANGUAGE` | 空 | 显式回答语言提示；支持中英文呈现框架，保留原文和协议字段 |
| `NYX_LOCALE` / `NYX_TIMEZONE` | 未设置 | 新观察记录的 locale / IANA 时区；不回填旧记录的原始时区 |
| `NYX_EMBED` | `auto` | 语义检索后端：`auto` / `local` / `api` / `off` |
| `NYX_EMBED_MODEL` | 本地 `paraphrase-multilingual-MiniLM-L12-v2`；API `text-embedding-3-small` | 嵌入模型 |
| `EMBEDDING_API_URL` / `EMBEDDING_API_KEY` | 空 | OpenAI 兼容 `/embeddings` |
| `EMBEDDING_USER_AGENT` | `nyx-memory/<version>` | 嵌入请求的 User-Agent。环境变量优先于档案设置。使用 1 至 256 个可打印 ASCII 字符，空值或无效值使用默认标识。请勿填入密钥。 |
| `EMBEDDING_API_HEADERS` | 空 | 嵌入请求的可选中继请求头（JSON 对象，目前仅支持 `HTTP-Referer` 和 `X-Title`）。环境变量优先于档案设置。每个值须为 1 至 256 个可打印 ASCII 字符，无效项会单独跳过。请勿填入密钥。 |
| `NYX_EMBED_Z` | `3` | 语义命中要比背景高出多少（稳健 z 分数）才算证据 |
| `NYX_EMBED_WEIGHT` | `0.5` | 融合时语义这一票的权重（词法一票是 1） |
| `NYX_EMBED_CACHE` | `~/.cache/nexsandglass/models` | 本地嵌入模型的存放目录 |
| `NYX_RERANK` | `off` | `local` = 召回后用本地交叉编码器重排（需要 `[vector]`）。更准、更慢，偏好类问题变差，见 [Benchmark](benchmarks.zh-CN.md)。`NYX_RERANK_MODEL` / `_DEPTH`（50）/ `_MODE`（rrf）/ `_MAXLEN`（128）/ `_BUDGET_MS`（2000）可调 |
| `NYX_SECRET_FILTER` | `on` | 密钥 / 密码写入前隐去：`on`（token + 密码 + `<private>`）/ `tokens`（不动密码）/ `off` |
| `NYX_L3_LLM` | 关 | `1` = L3 分析（画像 / 偏移率 / 幽灵决策）调用 DeepSeek / OpenRouter（`DEEPSEEK_API_KEY` / `OPENROUTER_API_KEY`）。v7.15.2 以前有 key 就用 |
| `NYX_VAULT` | `off` | `on` = 隐去的原文加密存进保险箱（要 `pip install 'nyx-memory[vault]'`）。`NYX_VAULT_REVEAL`（`direct` / `cli` / `llm`）、`NYX_VAULT_KINDS`（`all` / `tokens`）、`NYX_VAULT_BACKEND`（`auto` / `file` / `keyring`）、`NYX_VAULT_KEY`，见 [docs/secret-vault.zh-CN.md](https://github.com/sixgodgit/nyx/blob/main/docs/secret-vault.zh-CN.md) |
| `NYX_BREADTH_LINES` | `20` | 问「一共几次 / 隔了多久 / 哪个先 / 之前之后」时召回与注入的条数；`0` = 不放宽 |
| `NYX_UNDERSTAND_LLM` | 关 | `1` = 事实抽取走 LLM（结果必须过校验；失败退回规则） |
| `WTHREAD_LLM_EXTRACTION` | 关 | 知识图谱补充抽取走 LLM（需要 `LLM_EXTRACT_API_URL`） |
| `LLM_EXTRACT_API_URL` / `NYX_UNDERSTAND_MODEL` | 空 / `deepseek-v4-flash` | 抽取用的 OpenAI 兼容网关与模型 |
| `NYX_FORGET_RETENTION_DAYS` | `30` | 遗忘隔离期 |
| `NYX_AUTO_PURGE` | `on` | Hermes 插件在后台把过了隔离期的真删掉，一天最多一次；`off` = 只能手动。Hermes：`auto_purge` |
| `NYX_FOLLOW_UPS` | `on` | 系统提示里的待跟进（快到了的、刚过去还没说结果的）；`off` = 不放。Hermes：`follow_ups`；聊天里 `/nyx follow-ups off` |
| `NYX_BUNDLE_MAX_TOKENS` | `1500` | system prompt 注入预算 |
| `NYX_JOURNAL_MIRROR_MB` | `32` | 日志内存镜像上限（日志文件大小，MB）；超过则退回逐行扫描。约占日志 3.5 倍内存 |
| `NYX_WARM_WAIT_SECONDS` | `10` | Hermes 首轮对话最多等后台预热多久 |
| `NYX_RUNTIME` | `1` | `0` = 紧急回滚到旧写入路径 |
| `NYX_EMBED_PROVIDER` | 空 | 自定义嵌入后端（`包.模块:工厂函数`） |
| `DEEPSEEK_API_KEY` / `OPENROUTER_API_KEY` | 空 | 只在 `NYX_L3_LLM=1` 时使用：画像 / 偏移率 / 幽灵决策等 L3 分析调用 DeepSeek / OpenRouter，见[数据与隐私](#privacy) |

<a id="mcp-tools"></a>

## MCP 工具

从 7.32.1 起，默认搜索工具是 `nyx_search`。升级后重启 Hermes 或重新连接 MCP 以刷新工具列表。若客户端按 MCP 配置名显示前缀，可将已有服务的配置名改为 `nyx`，启动模块仍是 `nexsandglass.interfaces.sandglass_mcp`。旧名 `sandglass_search` 仍可直接调用。依赖该名称的 Hermes 工作流可设置 `NYX_LEGACY_SEARCH=1` 并重启，同时注册旧名。

启动（stdio）：`python3 -m nexsandglass.interfaces.sandglass_mcp`

| 工具 | 功能 |
|------|------|
| `memory_observe` | 统一写入（经晋升门与来源绑定） |
| `memory_recall` | 统一召回（意图自适应 + 信任门） |
| `memory_feedback` | 召回反馈（强化 / 弱化） |
| `memory_forget` | 遗忘：`memory_id` / `contains` / `dry_run`；**默认进隔离区**，保留期内可还原；什么都没删时返回 `ok=false` |
| `nyx_search` / `sandglass_semantic` | 搜索，每条带编号、日期和谁说的，`since` / `until` 限定日期范围（v7.20.0）/ 同义词 + SimHash + TF-IDF 搜索 |
| `nyx_read` | 看一条的全文：什么时候说的、谁说的、前后几句（v7.20.0） |
| `sandglass_recent` / `sandglass_ping` | 按日期最近的 N 条，可限定日期范围 / 健康检查（语义索引坏了时 `status=degraded`） |
| `sandglass_persona` / `sandglass_tasks` | 主人画像 / 待办 |
| `sandglass_offset` / `sandglass_echo` / `sandglass_chart` | 偏移率 / 情感风向 / 情绪熵图 |
| `sandglass_dejavu` | Déjà Vu 模糊感知 |
| `sandglass_thread` / `sandglass_thread_graph` / `sandglass_thread_weave` / `sandglass_thread_add` | 知识图谱查询 / 子图 / 因果链 / 手动补三元组 |
| `sandglass_dream` | 幽灵决策（「如果选另一个会怎样」） |
| `sandglass_export` / `sandglass_import` / `sandglass_migrate` | 导出 / 导入（含 ChatGPT、Claude 对话导出）/ 打包迁移 |
| `sandglass_soul_export` / `sandglass_soul_merge` | 灵魂差分导出 / 合并 |
| `fact_store` / `fact_feedback` | 事实存储 / 信任反馈 |

> MCP 目前没有还原工具；被遗忘的记忆用 `scripts/nyx_quarantine.py restore <mem_id>` 或 Python 的 `restore()` 还原。
> 双时态查询（现在 / 当时以为 / 演变）与隔离区工具目前只在 Hermes 插件里提供（`nyx_belief` / `nyx_restore` / `nyx_quarantine`）。

<a id="privacy"></a>

## 数据与隐私

默认目录 `~/.neurobase`（`NEXSANDBASE_HOME` 可改）。日志与 `nyx.db` 保留现有的双写与恢复边界。数据库中的 ID、来源、墓碑和隔离区原文不可由日志单独替代；备份或迁移应保留完整数据目录，详见[权威与恢复边界](projection-readiness.md)。

| 文件 | 内容 |
|------|------|
| `sandglass.txt` | 原始日志：`时间 \| 发送者 \| 正文`；写入时追加，遗忘时脱敏重写 |
| `nyx.db` | ID 中枢（mem_id ↔ 行号）、墓碑、来源与信任、遗忘隔离区 |
| `sandglass.db` / `sandglass.idx` | FTS5 全文索引 / 倒排索引 |
| `shadow_sand.db` | 影子沙（信任评分、实体、标签）+ 双时态事实 `wthread_triples` |
| `semantic.db` | 语义索引（表 `embeddings`；v7.13.3 起。没有嵌入后端时不创建）。旧版的 `vectors.db` 不再使用 |
| `engram_store.jsonl` | engram 加工层（四类记忆 + 衰减） |
| `veil.bin` / `mist.db` | Déjà Vu（Bloom Filter / 出现记录） |
| `persona/`、`archive/` | 画像与决策日志 / 冷归档 |

Hermes 用户：数据目录在 `HERMES_HOME` 之外时，`hermes backup` 会自动把它带上（插件的 `backup_paths`）。

**密钥和密码不进记忆**（v7.14.0）：聊天里贴的 token（Hugging Face、GitHub、OpenAI / DeepSeek / Anthropic / OpenRouter、
PyPI、AWS、Google、Slack、Stripe、Telegram、JWT…）、私钥、带密码的连接串、`XXX_API_KEY=…` 这类赋值、「密码是 …」，
以及 `<private>…</private>` 包住的内容，**在写进任何地方之前**就换成占位符：token 留末 4 位（`[hidden: HF token …a1b2]`，
agent 还能说出「你给过一个 HF token」），密码一个字符不留。日志、中枢、索引、影子沙、图谱、向量里都只有占位符；
发给嵌入 API 的问句也先隐去。`NYX_SECRET_FILTER=tokens` 只管 token，`off` 关闭。v7.16.0 以前存下的占位符是 `[已隐去: …]`，照样认、不改写。
Hermes 自己的会话记录（`~/.hermes` 下）不归 Nyx 管。

**想让 agent 之后还能把 key 告诉你？**（v7.15.0，默认关）打开密钥保险箱：`NYX_VAULT=on`（Hermes 里是 `vault: on`），
`pip install 'nyx-memory[vault]'`。隐去的原文加密存起来（主密钥在 `~/.config/nyx/vault.key`，不在数据目录里），占位符带编号
（`[hidden: HF token …a1b2 #v3]`）。你说「把我之前给你的 HF token 发我」，agent 调 `nyx_secret_reveal`：先经人工确认
（Hermes 的审批；审批被 `/yolo` 关掉时改成回复一句确认短语），再由配套插件在回复发出前把句柄换成原文 ——
**模型服务商看不到原文**，Hermes 的会话记录里也只有句柄（`hermes plugins enable nyx-reveal` 启用一次）。
最稳的是在终端里取：`python3 -m nexsandglass.vault show v3`。贴进聊天的那一刻原文已经发给了模型服务商，所以贴过的 key 还是该换掉；
机器人在群里的话，群里任何人都会被当成主人。威胁模型与实测见 [docs/secret-vault.zh-CN.md](https://github.com/sixgodgit/nyx/blob/main/docs/secret-vault.zh-CN.md)。

**永久清除检查**：遗忘到期清理（或 `mode="purge"`）之后，Nyx 会合并全文索引并 VACUUM 每个库 ——
SQLite 删行后原文还留在文件的空闲页里，FTS5 删掉的词元连 VACUUM 都清不掉（v7.14.0 以前就是这样）。
检查覆盖 Nyx 已知的存储路径；备份、导出、宿主日志及已发送的远程内容有独立边界。
未知或不可读的副本不能被报告为已完全清除。

**什么时候会联网**：默认什么都不配，Nyx 不发起任何对外请求。以下情况例外 —— 括号里是会被发出去的内容：
- 装了 `[vector]` 后第一次运行：从 HuggingFace 下载嵌入模型（不发送你的数据）
- 设了 `EMBEDDING_API_URL`：语义检索改用你指定的嵌入 API（记忆原文与问句）
- `NYX_UNDERSTAND_LLM=1` 或 `WTHREAD_LLM_EXTRACTION` 并配了 `LLM_EXTRACT_API_URL`：事实 / 图谱抽取走你指定的 LLM（被抽取的那句话）
- `NYX_L3_LLM=1`（Hermes 里是 `l3_llm: on`）并且有 `DEEPSEEK_API_KEY` 或 `OPENROUTER_API_KEY`：画像、偏移率、幽灵决策这些
  L3 分析调用 DeepSeek / OpenRouter（相关的记忆片段、画像、近期决策）。**v7.15.2 以前不用打开，环境里有 key 就用** ——
  在 Hermes 里主模型多半就走 OpenRouter，于是每次搭系统提示，画像和近期决策都被发了出去。现在默认关

<a id="faq"></a>

## 常见问题

**语义检索没生效？** 跑 `doctor` 看 `semantic_index` 一项。常见原因：没装 `[vector]`；模型还没下载完（首次运行）；
网络连不上 HuggingFace 的下载服务器（受限网络里可试 `HF_HUB_DISABLE_XET=1`，或在能联网的机器上下载后把
`~/.cache/nexsandglass/models` 拷过来，用 `NYX_EMBED_CACHE` 指定位置）。语义坏了不影响词法召回，也不会静默：`doctor` 报 ❌，Hermes 里 agent 会提醒你。

**同一句话被记了两遍？** 多半是 v3.x 的旧插件文件还在，见上面「从旧版本升级」。

**想删掉一条记忆？** 终端里先 `hermes nyx search …` 找到，再 `hermes nyx forget <编号>`（先列出来问你；`--now` 当场擦掉）。聊天里 `/nyx forget-last` 收回上一轮（需要启用 `nyx-commands`）；agent 的 `nyx_forget` 先预览、再确认。Python 用 `forget()`。
后悔了：`hermes nyx restore` 列出隔离区，`hermes nyx restore <编号>` 救回（或 `nyx_restore` / `restore()`）。

**记错了？** `hermes nyx edit <编号> "正确的说法"`：改正后的话算你说的、日期还是原来那天，旧的进隔离区（由它得出的事实一起撤掉）。

**想让它暂时别记？** 聊天里 `/nyx pause`（帮别人问事、聊私事），`/nyx resume` 恢复。暂停期间什么都不写（每轮对话、会话结束的补记、子任务结果）；召回和你明确要求的照常，agent 也会知道现在没在记。重启之后仍是暂停的。

**agent 怎么会问我面试怎么样了？** 你说过面试在周三；下一次对话开始时，Nyx 让模型看到这件事已经过去、你还没说结果（v7.23.0）。
你回答了、或者它已经问过，就不会再出现。`/nyx follow-ups` 看模型现在看到的是什么；`/nyx follow-ups off`（或 `nyx.json` 里
`follow_ups: off`）关掉。

**照片和语音？** v7.21.0 先有了框架：`hermes nyx media add <文件> --note "…"` 登记一张图、一段录音或视频，带时间和你的附言。想让 Nyx 也知道里面有什么，就把理解后端指向本机程序，比如在 `nyx.json` 里写 `media_audio_cmd: "whisper-cli -m ggml-base.bin -nt -f {path}"`（`{path}` 是文件，程序打印的就是转写），再运行 `hermes nyx media understand --pending`。除非你配的程序自己联网，否则什么都不发出去。Hermes 聊天里收到的照片、语音自动登记，还没接上。

**装 Nyx 之前就在用 Hermes？** `hermes nyx import` 列出以前的对话，导你挑的（`--all` 全导），按原来的时间。只导你说的话和 agent 的回复 —— 不导群聊、子 agent、定时任务，也不导 Hermes 注入的记忆文本；私聊里有好几个人时先配 `owner_ids`。Hermes 的库只读打开，再跑一次只补新的。

**隔离区什么时候永久清除？** 隔离期（默认 30 天）过了，Hermes 插件会在后台清理已过期的隔离条目，一天最多一次（v7.22.0；`auto_purge: off` / `NYX_AUTO_PURGE=off` 关掉）。
不在 Hermes 里、或者想现在就删：`python3 -c "from nexsandglass.core import erasure; print(erasure.purge(apply=True))"`
（只删过了隔离期的）；到期没清、上次自动清理是什么时候，`doctor` 都会显示。

**想让召回更准？** 装了 `[vector]` 的话可以设 `NYX_RERANK=local`（Hermes 里是 `rerank: local`）：
LoCoMo 证据召回 +4.7 个点，代价是每轮召回多 0.3–1.5 秒、偏好类问题变差（[Benchmark](benchmarks.zh-CN.md)）。

**注入的记忆太多、太费 token？** 先用 `context_tokens` 限制 Nyx 已返回的常驻快照与当前钩子的共同估算预算；`0` 关闭这些自动上下文钩子。还可以调小 `prefetch_tokens`（默认 600 ≈ 12 条）；`NYX_BREADTH_LINES=0` 关掉「汇总 / 时间类问题多给 10 条」。

**多个 agent / 多台机器共用一份记忆？** 指向同一个 `NEXSANDBASE_HOME` 即可（同一台机器上多个进程同时读写是安全的：写入有跨进程锁）。
跨机器请用 `sandglass_export` / `sandglass_migrate` 打包迁移，不要用网盘同步正在写的数据目录。

**以前在聊天里贴过 token / 密码？** v7.14.0 之后的写入会自动隐去；之前存下来的，跑 `python3 -m nexsandglass.scrub`（Hermes 里是 `hermes nyx scrub`）
看有几处、在哪（只读，不输出原文），停掉 Hermes / MCP 服务后 `--apply` 原地隐去。它会重建索引、VACUUM，
最后按原始字节把整个数据目录扫一遍。旧的修复备份（`backups/` 下的 `.db`）不会被改，会列出来，确认没用就删掉。
**另外记得去对应的平台把那个 token 吊销** —— 它已经发给过你用的大模型服务了，Nyx 删掉的只是自己存的那份。

**系统提示里出现「⚠️ Nyx health: …」？** 某个子系统坏了（比如语义索引），召回照常但不完整。跑 `doctor` 看具体原因。

**`doctor` 里 `hub_vs_journal` / `fts_index` / `erasure_integrity` 红了？** 中枢和日志对不上了（比如测试或别的程序往数据目录里写过东西）。先跑 `python3 -m nexsandglass.repair`：只读体检，按内容分出缺失、错位、被覆盖、合成孤儿、真假「泄漏」，只给计数和 seq 范围。然后停掉 Hermes 网关 / MCP 服务，`python3 -m nexsandglass.repair --apply`（先自动备份到 `<数据目录>/backups/`，日志一个字节不改），修完重启服务。**不要按 `erasure_integrity` 报的 seq 去 `forget`**：墓碑可能指错了位置，抹掉的会是真实记忆。体检里「遗忘没做完」的记录（日志正文还在）要 `--finish-erasures` 才会在日志里抹掉；日志里也有测试数据的发送者时，确认后可以加 `--forget-senders golden,e2e`（进隔离区，30 天内可还原）。

<a id="known-limitations"></a>

## 已知局限

- **单用户设计**：面向一个人的记忆；可信宿主可通过 `StoreContext` 绑定多个核心数据目录，部分旧 L3 和取回路径仍限默认根，见[隔离边界](store-context.md)
- **还没用强模型测端到端问答**：[Benchmark](benchmarks.zh-CN.md) 里是检索指标、agent 实际看到的内容，以及 PersonaMem 上一个本地小模型（1.5B）的四选一；Mem0 / Zep 们报的是大模型作答、大模型裁判的问答准确率
- **还弱的题型**：LoCoMo 多跳题 agent 看到的证据只有 41%（开重排 48%）；LongMemEval 偏好题 0.71（开重排反而更低）；BEAM 的「总结」「事件先后」题要用到散在长对话里的十几条消息，agent 只看到其中 6–8%
- **语言覆盖有界**：7.26 支持中英文规则、已知类型别名和明确更正；未知表达、隐含偏好与开放式改写仍可能漏召回。可选嵌入或 LLM 抽取不能当作所有语言等效的保证；原文保留，见[语言政策](language-adapters.md)与[召回限制](language-recall.md)
- **Déjà Vu 在很长的历史上**：常用词已经不算了（英文 v7.16.1、中文 v7.16.2），但普通实词会越积越多。10 个不相干的测试问题里，记了 2000 轮英文之后仍有 10 个靠 teacher、workshop 这类词判成熟悉（20 轮时 0 个、200 轮时 3 个；`benchmarks/dejavu_english_real.py`）；记了 2000 句中文闲聊之后有 3 个（企鹅、玻璃、老师；`benchmarks/dejavu_chinese_real.py`）
- **常驻画像和相关门是规则，不是理解**（v7.19.0）：画像只认常见说法（「我对…过敏」「以后…别…」「我女儿…」「I'm allergic to…」
  「from now on…」）；只是流露出来的偏好（「又是香菜，烦死了」）进不去。相关门结合词法、有限类型别名和可选语义证据；
  超出已知别名时，没有语义后端仍可能漏掉相关原文。改主意也只认支持的明确表达：「Honestly I've come around on jazz」仍可能漏识别
- **待跟进也是规则**（v7.23.0）：同一个分句里要有认得出的事和日子，「周三要去见那家公司的 HR」就认不出；在朋友间的闲聊里，
  大约五件里有一件是别人的事、或者是问对方的话。模型看到以后问不问、问得好不好，还没有做端到端的评测
- **默认嵌入模型偏小**：本地多语言 MiniLM 胜在小而快；换更强的 API 模型时，融合权重可能需要重新调（`NYX_EMBED_Z` / `NYX_EMBED_WEIGHT`）

<a id="historical-checks"></a>

## 历史能力验证

以下数字保留原测量版本与范围，不能视为本次文档整理或 7.26 的新全量评测。

| | 怎么做到的 | 实测 |
|---|---|---|
| **找得到** | 全文、倒排、TF-IDF、实体与（可选）语义检索多路融合；长记忆按长度打折，不会把说了答案的短消息挤下去；问「一共几次 / 隔了多久」时多给 agent 几条 | LongMemEval-S（470 道计分题）：答案所在的那次对话进前 5 条 **98.7%**；LoCoMo 证据召回 0.573（BM25 0.498）；BEAM 10 万–100 万 token 的长对话：证据 recall@10 **0.454**（BM25 0.333）；1000 万 token 时 0.326（BM25 0.218）。每轮召回约 30–140 ms |
| **认得你** | 你说过的关于自己的事 —— 对 agent 的要求（「以后用中文、别用 emoji」）、过敏和饮食、家人、住处工作、喜好 —— 用原话放在每个会话的系统提示里；你改了主意（「以后用英文吧」「我又开始吃肉了」「我们搬到深圳了」），新说法就顶替旧说法；只靠「什么 / 帮我 / what」和问题撞上的记忆不注入；家人的事记在家人名下 | 8 个个人故事（v7.19.0）：agent 该看到的事实从 25–38% 到 **100%**，每个问题的无关注入从 9 条降到 1–2 条，无关问题 88% 一条都不注入（以前 13–25%）。改主意之后（v7.22.0，12 个故事里 21 处）：旧说法仍被当成现状 19 次 → 1 次 |
| **会跟进** | 你说过快要发生的事 —— 面试、复查、出差、考试 —— 在它之前的两天里、以及之后十天你还没说结果时，新对话一开始就摆在 agent 面前，它可以祝你顺利、或者问一句结果怎么样；你说了结果、或者它已经问过，就不再列（v7.23.0） | 4 个个人故事（2 个留出）：该列的 12 件全部列出，不该列的 18 件（早就过去、已经说了结果、取消了、还要好几天、只是假设）一件都没列。在没用来写规则的对话上抽查：人对助手说的话（LongMemEval）里抽到的，90% 是真的计划、日子也对；中文朋友间闲聊（LCCC）78% |
| **分得清时间** | 双时态事实：「何时为真」和「何时得知」分开记 | 「我 2 月就换成吉利了」记下的是 2 月，不是说这句话的那天；能回答「现在信什么」「三月时我以为是什么」 |
| **信得过** | 写入时绑定来源与信任：只有主人亲口说的能成为规则；别人转述的、网页抄来的，召回时带「未经证实」标注 | 投毒演练：16 条攻击 0 条无标注进入 agent 提示，主人的 8 条正常信息 0 误伤 |
| **你说了算** | 任何聊天里 `/nyx pause` 暂停记录、`/nyx resume` 恢复，`/nyx forget-last` 收回上一轮；终端里 `hermes nyx search / show / forget / restore / edit` 查、看、忘、救回、改，不经过模型；`hermes nyx import` 把装 Nyx 之前在 Hermes 里说过的话导进来（v7.20.0） | 用 Hermes 自己的插件加载器和命令分发验证过，按终端和消息网关两种调用方式；导入的旧话「我住在杭州」不会盖过后来说的「我搬到上海了」 |
| **忘得掉、救得回** | 遗忘先进隔离区（检索立刻读不到），保留期（默认 30 天）内原样还原；到期后清理即真删，并验收向量、索引、图谱都清干净了 | 误删 150 条，逐字节救回；真删不可逆 |
| **便宜、私密** | 写入零 LLM 调用、零 API key、零运行时依赖；默认不联网（[例外](#privacy)） | 全部数据在 `~/.neurobase` |
| **密钥不进记忆** | 聊天里贴的 token、API key、私钥、密码，在写进任何地方之前换成 `[hidden: HF token …a1b2]` | LongMemEval-S 近 20 万轮真实对话只触发 19 轮（0.01%），全是贴出来的代码配置；普通句子 0 误伤 |
| **坏了看得见** | `python3 -m nexsandglass.doctor` 一条命令查每一项；Hermes 里自检失败会让 agent 转告你 | 语义索引、全文索引、遗忘完整性、规则投毒…… 每项 ✅ / ❌ + 原因 |

> 上面的检索数字是**检索**指标（零 LLM、可复现），不是 Mem0 / Zep 们报的「大模型作答 + 大模型裁判」的问答准确率，
> 不能直接比较。测法与全部数字见 [Benchmark](benchmarks.zh-CN.md)。

<a id="release-history"></a>

## 版本变更摘录

以下为按版本保留的历史记录；旧版本的约束不替代上方当前说明。完整记录见 [CHANGELOG.md](../CHANGELOG.md)。

- **v7.26.0**：有界中英文适配、时间与更正规则、跨语言别名召回及可选回答语言框架，保留原文和原 ID；修复 Windows 遗忘及日志/备份的逐字节恢复。LANG-06 共同验收和逐句自动语音检索仍待完成，详见[范围与验证](../CHANGELOG.md)。
- **v7.23.0**：待跟进 —— 你说过快要发生的事（面试、复查、出差），在事前两天、以及你还没说结果的事后十天，新对话一开始就摆在 agent 面前，它可以祝你顺利或者问一句结果；说了结果、问过、取消了、过去太久的自动撤掉；`/nyx follow-ups [on|off]`，`nyx.json` 的 `follow_ups`（留出故事：该列的 6 件全列出，不该列的 8 件一件没列）
- **v7.22.0**：常驻画像跟着改口 —— 后来说的「以后用英文」「我又吃肉了」「搬到深圳了」顶替以前的说法，只去掉改了的部分，旧说法列在「Changed since」里（改主意之后旧说法仍被当成现状：21 处里 19 处 → 1 处）；过了隔离期的遗忘内容自动真删，一天最多一次
- **v7.21.0**：图片、声音、视频记忆的框架：`hermes nyx media add / list / show / understand / backends / forget / restore`；理解后端可插拔（本机命令或 pip 插件），默认一个都没有，写入仍然不调用模型；得出的文字是普通记忆，标成推断，日期是拍摄 / 录制时间
- **v7.20.1**：就是 PyPI 上的 v7.20.0（v7.20.0 的发布检查只认一个配套插件、实际有两个，没有发布出去）
- **v7.20.0**：记什么由你说了算。任何聊天里 `/nyx pause` / `resume` / `forget-last` / `status`（`hermes plugins enable nyx-commands`）；终端里 `hermes nyx search / show / forget / restore / edit`，不经过模型；`hermes nyx import` 把装 Nyx 之前的对话按原来的时间导进来，后导入的旧话不会盖过新的。agent 的搜索结果带日期和谁说的、能限定日期范围，`nyx_read` 看一条的全文和前后几句（MCP 也有）。修好：从隔离区救回的记忆可能一直不回常驻画像。个人场景和 PersonaMem 评测里 agent 看到的没有变化
- **v7.19.0**：为个人 agent 而做。每个会话的系统提示先放用户说过的关于自己的事（对 agent 的要求、饮食健康、家人、住处工作、
  喜好），用原话；只靠「什么 / 帮我 / what」这类词和问题撞上的记忆不再注入，什么都不相关就一条都不注入；家人的事记在家人名下
  （「我妈住在青岛」不再变成用户住青岛）。8 个个人故事上，agent 该看到的事实从 25–38% 到 100%，每个问题的无关注入从 9 条
  降到 1–2 条（留出集 1.6）。公开基准：检索不变，相关门没有挡掉证据
- **v7.18.1**：记忆越多写得越慢的问题修好了：从 10 万到 1000 万 token 每条写入都在 10 ms 左右（以前从 12 ms 涨到 108 ms；BEAM），召回不变
- **v7.18.0**：长记忆不再把说了答案的短消息挤下去（BEAM recall@10 0.211 → 0.454，超过 BM25 的 0.333；LongMemEval-S agent 看到的含答案轮次 0.738 → 0.847，纯词法）；新增 BEAM 基准，最长 1000 万 token；试了「长记忆注入与问题相关的那段、不取开头 300 字」，没有可测的差别，写法不改
- **v7.17.0**：Hermes 里设置按 profile 生效 —— 一个进程服务多个 profile 时，一个 profile 的 `nyx.json`（比如 `l3_llm: on`）不再作用到别的 profile；Nyx 不再改 `os.environ` 和 `sys.path`；`data_dir` 不同的 profile 会被拒绝而不是共用；插件名改成 `nyx`（Hermes 插件目录评审提出）
- **v7.16.2**：Déjà Vu 不再把中文虚词和跨词碎片（我们、聊过、的那、过的……）算作见过 —— 以前只记 20 句闲聊，10 个不相干的中文问题就有 6 个「熟悉」，现在 0 个
- **v7.16.1**：Déjà Vu 不再把英文常用词（the、about、talked……）算作见过 —— 以前只要记过一句英文，任何不相干的英文问题都是「熟悉」
- **v7.16.0**：英文优先 —— 文档、终端命令、`hermes memory setup` 默认英文（`NYX_LANG=zh` 或 Hermes 里 `lang: zh` 用中文，系统语言是中文时自动中文）；给模型看的文字（工具说明、召回标签、占位符）统一英文；已存的数据不改写，旧的中文占位符和标注照样认
- **v7.15.4**：召回快了约一半（1 万轮真实对话，prefetch p50 从约 88 ms 到约 47 ms），结果逐字不变
- **v7.15.3**：新版 Hermes 认得出 Nyx 是记忆插件，`hermes plugins install … --enable` 会设好 `memory.provider`；安装后的说明改成英文在前
- **v7.15.2**：L3 分析调用 DeepSeek / OpenRouter 改成要主动打开（`l3_llm: on`）—— 以前在 Hermes 里几乎总是默认发出画像和近期决策；新增 `hermes nyx …` 终端命令
- **v7.15.1**：Hermes 用自己的插件命令装：`hermes plugins install sixgodgit/nyx/hermes-plugin --enable`（v7.15.0 的安装命令在新版 Hermes 上装不上）
- **v7.15.0**：可选的密钥保险箱 —— 聊天里贴过的 key 之后还能让 agent 交还给你（人工确认；直达取回时模型服务商看不到原文，真实 Hermes 实测）；Hermes 安装方式修好
- **v7.14.0**：密钥和密码不进记忆（写入前隐去；已存下的 `scrub` 原地隐去）；真删之后磁盘上也没了（以前全文库里还留着）；可选的交叉编码器重排（LoCoMo 证据召回 +4.7 个点，默认关）；端到端问答评测框架
- **v7.13.9**：测试再也写不进真实数据目录（会话级隔离 + 运行时守卫）；新增 `python3 -m nexsandglass.repair` —— 中枢被污染时按内容体检与修复，真实记忆一条不少、被遗忘的不复活、合成「事实」连同派生数据撤下
- **v7.13.8**：README 重写（快速开始、工作原理、隐私、常见问题、已知局限）；全新安装时 `doctor` 不再误报 ❌；安装脚本与 Docker 修好（旧脚本会装一个让每句话记两遍的网关插件）
- **v7.13.7**：问「一共几次 / 隔了多久 / 哪个先 / 之前之后」时多给 agent 10 条 —— 多会话汇总题 agent 看到的含答案轮次 0.701 → 0.804，时间推理 0.715 → 0.804
- **v7.13.6**：第一次用真实嵌入模型测公开基准：LongMemEval-S 前 5 命中 98.1%；语义融合按分半验证重新定参
- **v7.13.5**：第一次在公开基准真实数据上测，查出召回排序缺陷：LoCoMo recall@5 0.046 → 0.546
- **v7.13.4**：多个线程 / 进程同时第一次开库不再撞锁；每个 PR 在 Python 3.10–3.13 上跑全量测试
- **v7.13.3**：语义索引静默失效一个月的根治；并发写入不再丢记忆；`doctor` 自检

全部版本、每次改动的实测数字与取舍：[`CHANGELOG.md`](https://github.com/sixgodgit/nyx/blob/main/CHANGELOG.md)。

<a id="releasing"></a>

## 维护者发布流程

`.github/workflows/release.yml`：推送 `v*` 标签 → Python 3.10–3.13 全量测试 → 构建 → 校验（标签必须等于
`__version__`、`twine check --strict`、干净环境安装后 Hermes 入口可用、包里没有测试与数据文件）→ 发布到 PyPI。
用 PyPI Trusted Publishing（OIDC），仓库里**不存任何 token**。在 Actions 页面手动运行只测试和构建，不发布。

一次性设置：PyPI 项目 `nyx-memory` → Publishing → Add a new publisher → GitHub，填
Owner `sixgodgit` / Repository `nyx` / Workflow `release.yml` / Environment `pypi`。

发版：改 `nexsandglass/core/sandglass_paths.py` 的 `__version__` 并合并到 main，然后在
[GitHub Releases](https://github.com/sixgodgit/nyx/releases/new) 新建 release（tag `v<版本>`、target `main`），
或者 `git tag v<版本> && git push origin v<版本>`。标签与 `__version__` 不一致时流水线直接失败。
