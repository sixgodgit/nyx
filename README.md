<div align="center">

<h1>Nyx</h1>

**Memory that stays with your agent.**

Remember the original · Find the context · Keep control

[![PyPI](https://img.shields.io/pypi/v/nyx-memory?color=6f42c1)](https://pypi.org/project/nyx-memory/) [![Python](https://img.shields.io/badge/Python-3.10%2B-3776ab?logo=python&logoColor=white)](https://pypi.org/project/nyx-memory/) [![CI](https://github.com/sixgodgit/nyx/actions/workflows/ci.yml/badge.svg?branch=main)](https://github.com/sixgodgit/nyx/actions/workflows/ci.yml) [![License: MIT](https://img.shields.io/badge/License-MIT-2ea44f)](https://github.com/sixgodgit/nyx/blob/main/LICENSE)

**English** · [简体中文](https://github.com/sixgodgit/nyx/blob/main/README.zh-CN.md)

[Quick start](#quick-start) · [Capabilities](#capabilities) · [Configuration](#configuration) · [Benchmarks](#benchmark) · [Documentation](#documentation)

</div>

Nyx is a **local, single-user memory layer** for personal agents. Connect it to
[Hermes](https://github.com/NousResearch/hermes-agent), an MCP client, or your own Python application.
It keeps source-linked records, retrieves dated evidence, and tracks how facts and preferences change.
The default installation has **zero runtime dependencies** and needs no model or API key to record memories.

> **Current release: [7.34.0](https://github.com/sixgodgit/nyx/releases/tag/v7.34.0).**
> Voice recall now drops outdated results when a newer transcript reaches Nyx or Hermes changes sessions.
> Use `nyx recover --dry-run --json` to check an interrupted setup. Profile rollback preserves memories, vault entries and the shared Python environment.
> Hermes and MCP now advertise `nyx_search`. For standalone memory, run `nyx search Miso`. For a Hermes profile, use `hermes nyx search Miso`.
> [Search compatibility](https://github.com/sixgodgit/nyx/blob/main/docs/reference.md#mcp-tools) · [Vault setup](https://github.com/sixgodgit/nyx/blob/main/docs/agent-vault-setup.md) · [Agent setup](https://github.com/sixgodgit/nyx/blob/main/docs/agent-setup.md)

<a id="quick-start"></a>

## Quick start

Choose the integration that runs your agent. The PyPI package is **`nyx-memory`**;
the Python import is **`nexsandglass`**. Requires Python 3.10+.

### Hermes

**Agent-assisted setup or upgrade**. Use uvx to preview changes for the current Hermes profile, then apply them.

```bash
uvx --from 'nyx-memory==7.34.0' nyx setup --dry-run --json
uvx --from 'nyx-memory==7.34.0' nyx setup --apply --json
```

Existing memories, vault contents and storage locations stay in place. Restart Hermes when prompted.

**Manual installation**

```bash
hermes plugins install sixgodgit/nyx/hermes-plugin --enable
hermes config set memory.provider nyx
hermes gateway restart
```

For a terminal session, restart Hermes instead of its gateway. Hermes installs Nyx into its own
Python environment. Its standard text-agent hooks record turns and retrieve context automatically.

Optional chat commands and earlier conversation history:

```bash
hermes plugins enable nyx-commands
hermes nyx import
```

The import command lists conversations and asks before importing.
For semantic search, choose `sixgodgit/nyx/hermes-plugin-vector` instead of `hermes-plugin`;
the local model downloads on first use.

[Full Hermes guide](https://github.com/sixgodgit/nyx/blob/main/nexsandglass_hermes/README.md)
· [Older Hermes installation](https://github.com/sixgodgit/nyx/blob/main/docs/reference.md#installation)

### MCP clients

```bash
python -m pip install nyx-memory
claude mcp add nyx -- python -m nexsandglass.interfaces.sandglass_mcp
```

For Claude Desktop or another MCP client, add the server to its configuration:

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

Use the Python executable where Nyx is installed. MCP provides tools; the client controls when they run.
[Tool reference](https://github.com/sixgodgit/nyx/blob/main/docs/reference.md#mcp-tools).

### Python

```bash
python -m pip install nyx-memory
```

```python
from nexsandglass.runtime import StoreContext, observe, recall

with StoreContext("./nyx-data").bind():
    observe("My cat is called Miso.", source="user")
    print(recall("What is my cat called?").text)
```

`StoreContext` binds the core operations to an explicit local directory.
For evidence IDs, request correlation and complete-item context budgets, see the
[typed recall API](https://github.com/sixgodgit/nyx/blob/main/docs/recall-contracts.md).

<a id="capabilities"></a>

## What Nyx brings to your agent

| Capability | What you get |
| --- | --- |
| **Personal context** | Trusted owner statements about preferences, health, family and standing requests, supplied to supported Hermes context hooks. |
| **Evidence retrieval** | Full-text, inverted-index, TF-IDF and entity routes, bounded Chinese/English aliases, and optional semantic search. Results retain dates and sources. |
| **Changes over time** | Separate “when it was true” from “when it was learned”; preserve negation and supported preference corrections. |
| **Follow-ups** | Recognized, dated plans can appear near their due date and after it while the outcome is unknown. The agent decides whether to ask. |
| **Source boundaries** | Trust is bound at write time. Unverified sources are labelled; language metadata does not grant authority. |
| **Recoverable forgetting** | Quarantine removes memories from recall immediately. Restore during retention; permanent purge is irreversible. |
| **Familiarity signals** | Déjà Vu distinguishes unfamiliar queries from possible traces worth investigating, with documented false-positive limits. |

### A traceable memory path

1. **Record** the filtered original with an ID, source and observation time.
2. **Build views** for profile facts, follow-ups and search, retaining their source bindings.
3. **Retrieve and check** active evidence for relevance, trust and deletion state.
4. **Compose context** within a shared estimated-token budget, admitting complete evidence units.

Generated context has a content-free trace. Delivery and model use remain unknown until the host acknowledges them.
[Architecture and implementation](https://github.com/sixgodgit/nyx/blob/main/docs/reference.md#how-it-works).

### Voice through Hermes Conduit

Nyx can provide trusted profile facts and due follow-ups through `voice_prompt_block()` and a compatible
Conduit notifier. Select Nyx as the Hermes memory provider and enable the client's memory-sharing option.

With Conduit iOS 2.7.0 build 299 or newer and notifier 0.243.0 or newer, GPT-Live can
recall a trusted memory from the preceding turn in the same call. The client must have queued
the previous memory result. Enable Hermes memory in Conduit and select Nyx in Hermes.
[Voice setup](https://github.com/sixgodgit/nyx/blob/main/docs/conduit-voice.md)
· [Provider/client capability matrix](https://github.com/sixgodgit/nyx/blob/main/docs/plans/m2-voice-memory.md).

<a id="memory-control"></a>

## Your memory, your controls

With `nyx-commands` enabled, these run in Hermes without asking the model to manage your data:

| Action | Command |
| --- | --- |
| Check recording state | `/nyx status` |
| Pause or resume automatic recording | `/nyx pause` · `/nyx resume` |
| Quarantine this chat's last turn | `/nyx forget-last` |
| Inspect or disable follow-ups | `/nyx follow-ups` · `/nyx follow-ups off` |
| Search or inspect a record | `hermes nyx search Miso` · `hermes nyx show <id>` |
| Correct, forget or restore a record | `hermes nyx edit <id> "corrected text"` · `hermes nyx forget <id>` · `hermes nyx restore <id>` |

Quarantine retention defaults to **30 days**. Hermes automatically purges expired entries at most once a day
when `auto_purge` is enabled. Back up the complete data directory; a permanent purge cannot be undone.

Photos, recordings and video can also be registered through `hermes nyx media`.
Understanding requires a configured backend; there is no built-in model or automatic chat-media ingestion.
[Operations, media and troubleshooting](https://github.com/sixgodgit/nyx/blob/main/docs/reference.md#faq).

<a id="configuration"></a>

## Configuration

Start with `hermes memory setup`. Hermes stores per-profile settings in `$HERMES_HOME/nyx.json`
and API secrets in `.env`.

| Setting | Purpose |
| --- | --- |
| `data_dir` | Where this profile's Nyx data lives. Default: `~/.neurobase`. |
| `semantic` | `auto`, `local`, `api` or `off`; choose whether and how embeddings are used. |
| `context_tokens` | Shared estimated budget for Nyx's returned startup snapshot and current hook; `0` disables those automatic context hooks. |
| `response_language` | Explicit preferred answer language, separate from input language and interface wording. |
| `lang` | Terminal and setup language: `auto`, `en` or `zh`. |
| `follow_ups` · `auto_purge` | Control follow-up context and automatic purge of expired quarantine entries. |

For standalone Python/MCP, the corresponding environment options include `NEXSANDBASE_HOME`,
`NYX_EMBED`, `NYX_CONTEXT_TOKENS`, `NYX_RESPONSE_LANGUAGE` and `NYX_LANG`.

For a deployment check without opening local databases, run `hermes nyx status --json`.
Standalone installations can use `python -m nexsandglass status --json`. A successful preflight
still leaves live recall and model behavior to be tested.

```bash
hermes nyx doctor
# Standalone installation:
python -m nexsandglass.doctor
```

The doctor reports subsystem health and degraded paths. A successful check is not a measure of model answer quality.
[All options and defaults](https://github.com/sixgodgit/nyx/blob/main/docs/reference.md#configuration)
· [Language settings](https://github.com/sixgodgit/nyx/blob/main/docs/language-presentation.md).

<a id="privacy"></a>

## Data and privacy

Your memory lives in a local directory. The journal preserves raw-record compatibility; `nyx.db` retains
canonical IDs, source bindings and tombstones. **Keep the complete store when backing up or migrating**.
The journal alone does not replace the database's identity and lifecycle metadata.

The default installation makes no outbound requests. Optional features have explicit data paths:

| Option | Network use |
| --- | --- |
| Local embeddings | First-use model download; inference runs locally. |
| Embedding or extraction API | Sends the relevant text to the provider you configure. |
| L3 LLM analysis | Opt-in; sends relevant memory snippets to the configured model service. |
| Custom media backend | Follows the local command or backend you configure. |

The default secret filter hides recognized credentials before Nyx stores them. An optional encrypted vault
supports controlled retrieval. The agent host's own logs and content already sent to a model are outside Nyx's
deletion boundary.
[Storage and privacy reference](https://github.com/sixgodgit/nyx/blob/main/docs/reference.md#privacy)
· [Vault design](https://github.com/sixgodgit/nyx/blob/main/docs/secret-vault.md).

<a id="benchmark"></a>

## Benchmarks, with context

These are **published historical retrieval runs**, not a new 7.26 evaluation or end-to-end answer accuracy.
Versions, semantic settings, exclusions and reproduction commands are preserved in the full report.

| Dataset | Metric | Nyx | Reference |
| --- | --- | --- | --- |
| LongMemEval-S, 470 scored questions | At least one answer session in the top 5 | 0.987 | Session-level retrieval |
| LoCoMo, 1,536 scored questions | Labelled evidence recall@5 | 0.573 | BM25: 0.498 |
| BEAM, 100K–1M-token conversations | Labelled evidence recall@10 | 0.454 | BM25: 0.333 |

LongMemEval, LoCoMo and BEAM use different units and setups. Retrieval scores cannot be compared directly with
third-party LLM-answer/LLM-judge results. Nyx also documents personal scenarios, a small-model PersonaMem study,
known misses and bounded language regressions.

[Methods, complete results and reproduction](https://github.com/sixgodgit/nyx/blob/main/docs/benchmarks.md)
· [7.26 language checks and limits](https://github.com/sixgodgit/nyx/blob/main/docs/language-recall.md).

<a id="known-limitations"></a>

## Current scope and next steps

- **Single-user design.** Trusted hosts can bind separate core stores with `StoreContext`; some legacy L3 and reveal paths still require the default root.
- **Bounded language rules.** Known Chinese/English aliases and supported corrections work without embeddings. Unseen paraphrases, implicit preferences and ambiguous subjects can still be missed.
- **Backend-dependent semantics.** Local/API embeddings are optional. Missing or unready models leave degraded capability explicit.
- **Host-dependent behavior.** Generating context does not prove the agent received it, used it, followed an answer-language hint or made a good follow-up.
- **Long-context limits.** Multi-hop, summarization and event-ordering remain documented weak spots. Déjà Vu familiarity can produce false positives as history grows.

M1 and the [scoped LANG-06 validation](docs/language-acceptance.md) shipped in earlier
versions. 7.27.0 adds M2 working memory and adjacent-turn GPT-Live recall. Device timing and
model use still require live-call validation.
[Roadmap and evidence](https://github.com/sixgodgit/nyx/blob/main/PLAN.md)
· [Detailed limitations](https://github.com/sixgodgit/nyx/blob/main/docs/reference.md#known-limitations).

<a id="documentation"></a>

## Documentation

| Looking for… | Start here |
| --- | --- |
| Complete installation, settings, tools and FAQ | [Reference](https://github.com/sixgodgit/nyx/blob/main/docs/reference.md) |
| Hermes setup and commands | [Hermes provider guide](https://github.com/sixgodgit/nyx/blob/main/nexsandglass_hermes/README.md) |
| Original evidence and typed recall | [Recall contracts](https://github.com/sixgodgit/nyx/blob/main/docs/recall-contracts.md) · [Context budgets](https://github.com/sixgodgit/nyx/blob/main/docs/context-composition.md) |
| Core store isolation and view recovery | [StoreContext](https://github.com/sixgodgit/nyx/blob/main/docs/store-context.md) · [Projection recovery](https://github.com/sixgodgit/nyx/blob/main/docs/projection-readiness.md) |
| Bilingual rules and presentation | [Adapters](https://github.com/sixgodgit/nyx/blob/main/docs/language-adapters.md) · [Time](https://github.com/sixgodgit/nyx/blob/main/docs/language-time.md) · [Recall](https://github.com/sixgodgit/nyx/blob/main/docs/language-recall.md) · [Presentation](https://github.com/sixgodgit/nyx/blob/main/docs/language-presentation.md) |
| Familiarity and secrets | [Déjà Vu](https://github.com/sixgodgit/nyx/blob/main/docs/dejavu.md) · [Secret vault](https://github.com/sixgodgit/nyx/blob/main/docs/secret-vault.md) |
| Measurements or release process | [Benchmarks](https://github.com/sixgodgit/nyx/blob/main/docs/benchmarks.md) · [Maintainer guide](https://github.com/sixgodgit/nyx/blob/main/docs/reference.md#releasing) |

<a id="mcp-tools"></a>

**MCP tool index:** [the complete tool table](https://github.com/sixgodgit/nyx/blob/main/docs/reference.md#mcp-tools)
includes search, source reads, feedback, import/export and quarantine behavior.

## Origins and license

Nyx builds on **NexSandglass**, created by NexLSL and its contributors under MIT in June 2026.
The original journal, retrieval, graph, analysis and MCP work remains part of its history;
the Python package name `nexsandglass` is retained.

Since v3.0, sixgodgit has maintained Nyx and added the memory runtime, identity hub, quarantine,
source trust, temporal facts, Hermes provider and subsequent capabilities. The complete commit history is preserved.
Thanks to NexLSL and the NexSandglass contributors.

**MIT** · [License](https://github.com/sixgodgit/nyx/blob/main/LICENSE)
· [Changelog](https://github.com/sixgodgit/nyx/blob/main/CHANGELOG.md)
· [Report an issue](https://github.com/sixgodgit/nyx/issues)
