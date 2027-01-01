<div align="center">

<h1>Nyx</h1>

**Local memory for personal agents, grounded in what you actually said.**

[![PyPI](https://img.shields.io/pypi/v/nyx-memory?color=6f42c1)](https://pypi.org/project/nyx-memory/) [![Python](https://img.shields.io/badge/Python-3.10%2B-3776ab?logo=python&logoColor=white)](https://pypi.org/project/nyx-memory/) [![CI](https://github.com/sixgodgit/nyx/actions/workflows/ci.yml/badge.svg?branch=main)](https://github.com/sixgodgit/nyx/actions/workflows/ci.yml) [![License: MIT](https://img.shields.io/badge/License-MIT-2ea44f)](https://github.com/sixgodgit/nyx/blob/main/LICENSE)

**English** · [简体中文](https://github.com/sixgodgit/nyx/blob/main/README.zh-CN.md)

[Quick start](#quick-start) · [Capabilities](#how-nyx-uses-memory) · [GPT-Live](#voice-with-conduit-gpt-live) · [Controls](#find-correct-and-forget) · [Recovery](#configuration-and-recovery) · [Vault](#credential-vault) · [Benchmarks](#benchmarks) · [Docs](#documentation)

</div>

Nyx stores long-term memory locally for **one user**. It retrieves dated records with their sources, tracks changes and lets you inspect, correct or forget what it keeps. The base package needs Python 3.10+ and has no third-party runtime dependencies. Recording and basic search work without a model or API key.

> **Last week** — “I left the spare brass key in the blue drawer.”
>
> **Today** — “Where did I leave the spare brass key?”
>
> Nyx can retrieve last week's note so the agent can tell you where you last left the key. Knowing whether it is still there takes a fresh observation.

**[v7.39.0](https://github.com/sixgodgit/nyx/releases/tag/v7.39.0)** adds an offline Pulse check and keeps late imports from reviving a withdrawn interest. [Changelog](https://github.com/sixgodgit/nyx/blob/main/CHANGELOG.md)

<a id="quick-start"></a>

## Quick start

| Goal | Integration | When memory runs |
| --- | --- | --- |
| Remember text conversations automatically | [Hermes](#install-or-upgrade-nyx-in-hermes) | Standard text hooks record turns and retrieve context |
| Ask natural follow-ups in voice calls | [Conduit GPT-Live](#voice-with-conduit-gpt-live) | Compatible clients can request memory at startup and during a call once sharing is enabled |
| Give Claude Code or another client memory tools | [MCP](#mcp-clients) | The client decides when to call `nyx_search` and other tools |
| Build memory into an application | [Python](#python) | Your code chooses the store and when to read or write |

<a id="hermes"></a>

### Install or upgrade Nyx in Hermes

**If your agent manages the host, give it this request.**

> Install or upgrade Nyx to 7.39.0 for the active Hermes profile. Preview changes first. Preserve my memories, vault, data directory and permissions. Stop and explain any provider conflict, profile mismatch or failed safety check. Verify that Hermes loads Nyx and tell me if a restart is needed. Keep secrets, raw configuration and backups out of chat.

**Run setup from a terminal**

Use the account and profile that run [Hermes](https://github.com/NousResearch/hermes-agent). Have Git and [uv](https://docs.astral.sh/uv/) available.

- To target a specific profile, pass its absolute path with `--hermes-home`.
- For an existing local vault, choose `nyx-memory[vault]` or `nyx-memory[vault-keyring]` as described in the [setup guide](https://github.com/sixgodgit/nyx/blob/main/docs/agent-setup.md). Keep the version pin.
- If isolation is required, add `--require-isolated` to both commands.

```bash
uvx --from 'nyx-memory==7.39.0' nyx setup --dry-run --json
```

The command above only previews changes. Check that `ok` is `true` and review `actions` before applying the plan.

```bash
uvx --from 'nyx-memory==7.39.0' nyx setup --apply --json
```

Look for `ok=true` and `verified=true`. If `next_action` is `restart_hermes`, reopen your terminal session or run `hermes gateway restart` when convenient. Setup leaves your active session running.

```bash
hermes memory status
hermes nyx status --json
```

Check for provider `nyx` and status `available`. Try the spare-key example in a regular text conversation, then ask where you left the key. To inspect the record, run `hermes nyx search "brass key"`.

<details>
<summary>Manual installation, semantic search and importing past conversations</summary>

Recent Hermes versions can install the official plugin directly. Selecting the provider changes the active profile.

```bash
hermes plugins install sixgodgit/nyx/hermes-plugin --enable
hermes config set memory.provider nyx
```

Restart and verify as above. For local semantic search, use the plugin path `sixgodgit/nyx/hermes-plugin-vector`. It downloads a model on first use. To import older conversations, run `hermes nyx import` and review the session list before confirming.

[Hermes guide](https://github.com/sixgodgit/nyx/blob/main/nexsandglass_hermes/README.md) · [Older Hermes versions](https://github.com/sixgodgit/nyx/blob/main/docs/reference.md#installation)

</details>

<a id="mcp-tools"></a>

### MCP clients

For Claude Code, run these commands in your chosen Python environment.

```bash
python -m pip install nyx-memory
claude mcp add nyx -- python -m nexsandglass.interfaces.sandglass_mcp
```

<details>
<summary>Claude Desktop and other clients that use JSON configuration</summary>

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

If the client cannot find Nyx, set `command` to the absolute path of the Python interpreter where you installed it.

</details>

Reconnect the client and look for `nyx_search`. MCP provides tools for search, source reads, feedback and more. Automatic conversation capture depends on the host integration. [Tool reference](https://github.com/sixgodgit/nyx/blob/main/docs/reference.md#mcp-tools)

<a id="python"></a>

### Python

Run `python -m pip install nyx-memory`, then try this in an empty directory. The PyPI distribution is `nyx-memory` and the Python import remains `nexsandglass`.

```python
from nexsandglass.runtime import StoreContext, observe, recall

with StoreContext("./nyx-data").bind():
    observe("I left the spare brass key in the blue drawer.", source="user")
    print(recall("Where did I leave the spare brass key?").text)
    # I left the spare brass key in the blue drawer.
```

This example writes to `./nyx-data`. In an application, the host selects the authorized store and assigns the source. Reserve `source="user"` for the user's own statements. [Typed recall API](https://github.com/sixgodgit/nyx/blob/main/docs/recall-contracts.md)

<a id="capabilities"></a>

## How Nyx uses memory

| Capability | What it does in a conversation |
| --- | --- |
| **Original evidence** | Keeps the filtered record with an ID, date and source. Unverified material such as tool output carries a source label. |
| **Cross-session search** | Combines full-text, entity and TF-IDF retrieval with supported English and Chinese aliases. Local or remote embeddings are optional. |
| **Changes over time** | Tracks when a fact applied and when it was learned. Supported corrections and negation preserve the history behind a preference. |
| **Working memory** | For supported short follow-ups from the same speaker, Hermes can revisit the previous turn's single trusted source. Hosts can also track a task, scene version and pending items explicitly. |
| **Personal context** | Supplies trusted preferences, standing requests and upcoming plans. The agent decides whether to ask a follow-up. |
| **Context limits** | Fits complete evidence within a shared budget that includes headings, dates and source labels. Diagnostics can trace evidence IDs without recording the text. |

Use `hermes nyx media` to register photos, recordings and video. Content analysis requires a configured backend. Automatic chat-media ingestion is still pending. [How it works](https://github.com/sixgodgit/nyx/blob/main/docs/reference.md#how-it-works) · [Context budgets](https://github.com/sixgodgit/nyx/blob/main/docs/context-composition.md)

<a id="voice"></a>

## Voice with Conduit GPT-Live

**Do I need to say “search Nyx” every time?** Compatible GPT-Live clients can request memory automatically from a settled transcript. For ChatGPT subscription calls, check both ends of the connection.

1. **Hermes** — Select `nyx` as the active profile's memory provider and install a compatible Conduit notifier. An MCP connection alone leaves the provider selection unchanged.
2. **Conduit** — Check Nyx under **Memory and delegation** and enable **Use Hermes memory** in GPT-Live settings. The voice service receives the selected memory when you share it.
3. **Start a new call** — Adjacent-turn follow-ups require Conduit iOS **2.7.0 build 299** or later and notifier **0.243.0** or later.

| Stage | What happens |
| --- | --- |
| Call startup | A compatible host can request trusted profile facts and due follow-ups. |
| A finished utterance | The client can start a time-limited lookup. An original record and its qualifications must fit together or the record is omitted. |
| An immediate follow-up | If the client queued one trusted result, Nyx can reread that source for a supported short follow-up in the same call. |
| Correction, hang-up or reconnect | Nyx drops superseded revisions it knows about. The client checks the live connection, sharing permissions and latest transcript, and rotates the call ID on reconnect. |

**When a call is saved** — With [notifier 0.318.0 or later](https://github.com/kaishi00/hermes-conduit-notifier/pull/1819) and a compatible Hermes memory manager, Nyx checks the saved call ID and turn index before recording. Retrying the same turn or reimporting its saved session skips an existing record, even after you forget it. A new saved call ID counts as a separate call. Updating Nyx alone leaves older call-end integrations unchanged.

**Check recall locally.** Ask your agent to run `nyx voice-check`. It uses disposable profiles with synthetic facts, reports the number of exact source matches and flags unrelated results. It requires no API key. Real calls, device latency and model use need separate checks. [Test guide](https://github.com/sixgodgit/nyx/blob/main/docs/voice-check.md)

**Did the model use my memory?** In a compatible Hermes chat, `/nyx delivery` counts contexts generated, sent and confirmed in requests that received a response. Model use stays unknown until an independent assessment identifies the evidence used. GPT-Live can indicate queue acceptance on a later turn. The chat command cannot inspect a separate voice session. [What Nyx can verify](https://github.com/sixgodgit/nyx/blob/main/docs/host-context.md#trace-boundary)

A [seven-turn replay](https://github.com/sixgodgit/nyx/blob/main/docs/plans/m2-continuous-interaction.md) exercised Chinese and English follow-ups, reconnects and timeouts with Conduit's Swift coordinator, the notifier route and Nyx. **The send queue was simulated.** A voice model may start answering before recall finishes. Device latency and actual model use still need live-call testing.

[Startup memory](https://github.com/sixgodgit/nyx/blob/main/docs/conduit-voice.md) · [In-call recall](https://github.com/sixgodgit/nyx/blob/main/docs/bounded-voice-recall.md) · [Other voice modes](https://github.com/sixgodgit/nyx/blob/main/docs/plans/m2-voice-memory.md)

### Optional interests in Pulse reports

Suppose you once said “I like robotics.” A recent chat mentions a new robotics lab. A compatible Conduit notifier can use that connection when choosing an interest card for your next regular Pulse report. Pulse can still skip it.

**Off by default.** Choose topics and a single private profile. Nyx shares only a matching label and the date of the earlier statement. Your Pulse model can see both, along with the chat context Pulse already uses. Updating Nyx alone cannot turn this on. [Requirements and controls](https://github.com/sixgodgit/nyx/blob/main/docs/pulse-interests.md)

Run `nyx pulse-check` to try 22 cases in temporary profiles without a phone or a model. You can also [score de-identified report feedback](https://github.com/sixgodgit/nyx/blob/main/docs/pulse-interests.md#offline-checks).

<a id="memory-control"></a>

## Find, correct and forget

| Where | Action | Command or tool |
| --- | --- | --- |
| Hermes or MCP | Agent search | `nyx_search` |
| Standalone terminal | Search the standalone store | `nyx search "brass key"` |
| Hermes terminal | Search the active profile or read a record | `hermes nyx search "brass key"` · `hermes nyx show <id>` |
| Hermes terminal | Correct a record | `hermes nyx edit <id> "corrected text"` |
| Hermes terminal | Forget or restore | `hermes nyx forget <id>` · `hermes nyx restore <id>` |
| Hermes chat | Check, pause or resume recording | `/nyx status` · `/nyx pause` · `/nyx resume` |
| Hermes chat | Quarantine the last turn or inspect follow-ups | `/nyx forget-last` · `/nyx follow-ups` |

For chat commands, run `hermes plugins enable nyx-commands` and restart Hermes. Hermes workflows that require the old `sandglass_search` tool can set `NYX_LEGACY_SEARCH=1` and restart.

**Forgetting immediately excludes a record from recall.** Quarantine lasts **30 days** by default. With `auto_purge` enabled, Hermes purges expired records at most once a day. Permanent purge is irreversible. Automatic cleanup, manual purge and immediate forgetting all leave vault credentials intact.

<a id="configuration"></a>

## Configuration and recovery

Use `hermes memory setup` to configure the active profile. Hermes keeps Nyx settings in `$HERMES_HOME/nyx.json`. Use the host's secret configuration for API keys.

| Setting | Purpose |
| --- | --- |
| `data_dir` | Defaults to `~/.neurobase`. Choose distinct directories for profiles that need separate stores. |
| `semantic` | Select `auto`, `local`, `api` or `off` for embeddings. |
| `embedding_user_agent` | Embedding API client name. Defaults to `nyx-memory/<version>`. Override with `EMBEDDING_USER_AGENT`. |
| `context_tokens` | Estimated budget shared by the startup snapshot and current context. Set `0` to disable those automatic hooks. |
| `response_language` · `lang` | Preferred answer language and terminal interface language, respectively. |
| `followup_cooldown_hours` | Wait before suggesting the same event again after confirmed application. Default 24 hours, range 0–168. Set 0 to disable the cooldown. Manual lists include cooling events. |
| `follow_ups` · `auto_purge` | Control follow-up context and automatic cleanup of expired records. |

Standalone and MCP users can select a store with `NEXSANDBASE_HOME`. If setup reports `storage_conflict`, check whether that variable and the active profile’s `data_dir` point to different locations. Verify the intended store before retrying the preview. Leave both directories intact.

[Options and environment variables](https://github.com/sixgodgit/nyx/blob/main/docs/reference.md#configuration) · [Language settings](https://github.com/sixgodgit/nyx/blob/main/docs/language-presentation.md)

**If setup stops midway**, stop concurrent installers and profile edits. Keep `.nyx-installing` in place. On POSIX hosts with directory locking, preview recovery using the original profile, vault dependencies and isolation requirements.

```bash
uvx --from 'nyx-memory==7.39.0' nyx recover --dry-run --json
```

- With `risk=safe` and `ok=true`, review the actions and replace `--dry-run` with `--apply` if needed. An empty action list needs no further work.
- `confirmation_required` appears when previewing a rollback with `--rollback <backup-name>`. Confirm the selected backup before applying it. Rollback restores compatible plugins and managed configuration. The shared Python package, memories, vault and keys stay in place.
- For `blocked`, keep the evidence for review. Windows hosts and older backups without integrity records need manual review.

For runtime issues, check the profile and vault settings with `hermes nyx status --json`, then inspect subsystems with `hermes nyx doctor`. Standalone installations provide `nyx status --json` and `nyx doctor`.

[Setup and rollback](https://github.com/sixgodgit/nyx/blob/main/docs/agent-setup.md) · [Status reports](https://github.com/sixgodgit/nyx/blob/main/docs/agent-status.md) · [Diagnostics and troubleshooting](https://github.com/sixgodgit/nyx/blob/main/docs/reference.md#faq)

<a id="privacy"></a>

## Data and privacy

Basic retrieval runs locally. Local embeddings require a first-use model download. Remote embeddings, extraction, analysis and chat models can send relevant text to their providers. Media processing follows the selected backend. Nyx cannot retract context already sent to a model or delete other systems' logs.

**Back up the complete data directory.** The journal preserves the original records and `nyx.db` holds record IDs, source bindings and deletion state. Keep vault keys separate from backups. [Storage reference](https://github.com/sixgodgit/nyx/blob/main/docs/reference.md#privacy)

<a id="vault"></a>

### Credential vault

The default filter hides recognized credentials before recording memories. The vault is opt-in. Regular upgrades preserve the current backend and access policy.

| Mode | Who can see plaintext |
| --- | --- |
| [Local vault](https://github.com/sixgodgit/nyx/blob/main/docs/secret-vault.md) | The owner can retrieve values under the configured disclosure and confirmation policy. |
| [Model-only checks](https://github.com/sixgodgit/nyx/blob/main/docs/plans/vault-agent-access.md#凭证格式核验) | This optional encrypted-file policy disables Nyx terminal and chat disclosure. After approval, a designated model receives the credential. Chat receives only pass, fail or unknown. |
| [Isolated Linux service](https://github.com/sixgodgit/nyx/blob/main/docs/vault-service.md) | A separate account holds the database and keys. Format checks require an operator grant and Hermes approval. The service exposes no plaintext read command. |

**The selected model provider receives plaintext for format checks.** Host administrators remain trusted. A format check cannot establish whether a credential still works. Permanent deletion in the isolated service requires an operator to confirm with a receipt after a hold of at least **seven days**.

Administrators can deploy the systemd service with `nyx vault-setup` or use `--repair` to restore a missing unit from a verified deployment record. Repair stops if keys or the database are missing. [Deployment and repair](https://github.com/sixgodgit/nyx/blob/main/docs/agent-vault-setup.md)

<a id="benchmark"></a>

## Benchmarks

These historical retrieval runs measure whether relevant evidence appears near the top of the results. The datasets use different scoring units. Answer accuracy and voice-model use require separate measurements.

| Dataset | Metric | Nyx | Reference |
| --- | --- | --- | --- |
| LongMemEval-S, 470 scored questions | At least one answer session in the top 5 | 0.987 | Session-level retrieval |
| LoCoMo, 1,536 scored questions | Labelled evidence recall@5 | 0.573 | BM25: 0.498 |
| BEAM, 100K–1M-token conversations | Labelled evidence recall@10 | 0.454 | BM25: 0.333 |

[Methods, versions and reproduction](https://github.com/sixgodgit/nyx/blob/main/docs/benchmarks.md) · [Chinese and English validation](https://github.com/sixgodgit/nyx/blob/main/docs/language-acceptance.md)

<a id="known-limitations"></a>

### Current limits

Nyx is designed for one user. Some legacy analysis and credential retrieval paths require the default storage root. Chinese and English rules cover known aliases and explicit corrections. Implicit preferences, unfamiliar paraphrases, multi-hop reasoning and event ordering remain challenging. Déjà Vu can report false familiarity as history grows.

Next steps include testing on devices and measuring how often models use retrieved evidence. [Roadmap and evidence](https://github.com/sixgodgit/nyx/blob/main/PLAN.md) · [Detailed limitations](https://github.com/sixgodgit/nyx/blob/main/docs/reference.md#known-limitations)

<a id="documentation"></a>

## Documentation

| Topic | Recommended reading |
| --- | --- |
| Installation and everyday use | [Reference](https://github.com/sixgodgit/nyx/blob/main/docs/reference.md) · [Hermes guide](https://github.com/sixgodgit/nyx/blob/main/nexsandglass_hermes/README.md) · [Agent setup](https://github.com/sixgodgit/nyx/blob/main/docs/agent-setup.md) |
| Continuous interaction | [Working memory and replay](https://github.com/sixgodgit/nyx/blob/main/docs/plans/m2-continuous-interaction.md) · [Voice recall](https://github.com/sixgodgit/nyx/blob/main/docs/bounded-voice-recall.md) |
| Evidence and storage | [Recall contracts](https://github.com/sixgodgit/nyx/blob/main/docs/recall-contracts.md) · [Store isolation](https://github.com/sixgodgit/nyx/blob/main/docs/store-context.md) · [View recovery](https://github.com/sixgodgit/nyx/blob/main/docs/projection-readiness.md) |
| Language and retrieval | [Adapters](https://github.com/sixgodgit/nyx/blob/main/docs/language-adapters.md) · [Time](https://github.com/sixgodgit/nyx/blob/main/docs/language-time.md) · [Recall](https://github.com/sixgodgit/nyx/blob/main/docs/language-recall.md) · [Familiarity](https://github.com/sixgodgit/nyx/blob/main/docs/dejavu.md) |
| Vault, evaluation and releases | [Isolated service](https://github.com/sixgodgit/nyx/blob/main/docs/agent-vault-setup.md) · [Benchmarks](https://github.com/sixgodgit/nyx/blob/main/docs/benchmarks.md) · [Release process](https://github.com/sixgodgit/nyx/blob/main/docs/reference.md#releasing) |

## Origins and license

Nyx builds on **NexSandglass**, created by NexLSL and its contributors under MIT in June 2026.
The project retains its original journal, retrieval, graph, analysis and MCP history, along with the Python package name `nexsandglass`.

Since v3.0, sixgodgit has maintained Nyx and added the memory runtime, identity hub, quarantine,
source trust, temporal facts, Hermes provider and subsequent capabilities. The complete commit history is preserved.
Thanks to NexLSL and the NexSandglass contributors.

**MIT** · [License](https://github.com/sixgodgit/nyx/blob/main/LICENSE)
· [Changelog](https://github.com/sixgodgit/nyx/blob/main/CHANGELOG.md)
· [Report an issue](https://github.com/sixgodgit/nyx/issues)
