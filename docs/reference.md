# Nyx reference

[Back to README](../README.md) · [简体中文](reference.zh-CN.md)

Detailed installation, configuration, tools and troubleshooting. Historical measurements retain their original versions and limits; current publication and progress are recorded in [PLAN.md](../PLAN.md).

[Integration](#installation) · [Installation and upgrades](#install-options) · [How it works](#how-it-works) · [Modules](#features) · [Déjà Vu](#dejavu) · [Configuration](#configuration) · [MCP tools](#mcp-tools) · [Data and privacy](#privacy) · [FAQ](#faq) · [Known limitations](#known-limitations) · [Historical capability checks](#historical-checks) · [Release history notes](#release-history) · [Releasing](#releasing)

<a id="installation"></a>

## Integration

### Hermes (recommended)

```bash
hermes plugins install sixgodgit/nyx/hermes-plugin --enable
hermes config set memory.provider nyx
```

Restart Hermes (gateway: `hermes gateway restart`) and you are done. Only the `hermes` command is needed — nothing has
to be installed in the system Python first: Hermes puts the plugin in `~/.hermes/plugins/nyx/` and installs its declared
dependency, nyx-memory, into **its own** environment (re-applied after `hermes update`).
For semantic search (paraphrases and cross-language matches; downloads a ~470 MB model on first run), install
`sixgodgit/nyx/hermes-plugin-vector` instead.
[Secret vault](https://github.com/sixgodgit/nyx/blob/main/docs/secret-vault.md): also run `hermes plugins enable nyx-reveal`
and set `vault` to `on` in `hermes memory setup`.

Two optional steps (v7.20.0):

```bash
hermes plugins enable nyx-commands    # /nyx status · pause · resume · forget-last · follow-ups in any chat
hermes nyx import                     # bring in your earlier Hermes conversations (lists them first, asks before importing)
```

<details>
<summary>Older Hermes (no <code>--no-deps</code> in <code>hermes plugins install --help</code>, e.g. hermes-agent 0.19.x from PyPI)</summary>

Older versions do not install the dependencies a plugin declares and do not read pip entry points. Install nyx-memory
into the Python Hermes runs on, then write the entry file:

```bash
pip install nyx-memory                       # the same Python as Hermes
python3 -m nexsandglass_hermes install       # also works on newer Hermes: there it runs the two commands above for you
```

`install` finds the Python Hermes uses from the `hermes` command (including `#!/bin/sh` wrapper scripts), installs
nyx-memory there if it is missing, writes the entry file in `plugins/nyx/`, sets `memory.provider: nyx`, and finally
loads it once with Hermes's own loader to confirm. `--check` only checks.
</details>

From then on every turn is remembered and recalled automatically. The agent also gets tools such as `nyx_search`
(with dates and a date range), `nyx_read` (one memory in full, with what was said around it), `nyx_belief` (what is
believed now / what was believed then), `nyx_forget` / `nyx_restore` (forget and restore) and `nyx_health`
(self-check). In the terminal: `hermes nyx search 花生 --since 2026-03`, `hermes nyx show <id>`,
`hermes nyx forget / restore / edit <id>`, `hermes nyx doctor` and more. Full guide:
[`nexsandglass_hermes/README.md`](https://github.com/sixgodgit/nyx/blob/main/nexsandglass_hermes/README.md).

### MCP (Claude Desktop / Claude Code / any MCP client)

```bash
pip install nyx-memory
claude mcp add nyx -- python3 -m nexsandglass.interfaces.sandglass_mcp     # Claude Code
```

For other clients, add this to the config file:

```json
{ "mcpServers": { "nyx": { "command": "python3", "args": ["-m", "nexsandglass.interfaces.sandglass_mcp"] } } }
```

27 tools; see [MCP tools](#mcp-tools).

### Python

```python
from nexsandglass.runtime import observe, recall, forget, restore

observe("My cat is called Miso and she hates the vacuum cleaner", source="user")   # source="user" = said by the user
print(recall("what is my cat called").text)    # → My cat is called Miso and she hates the vacuum cleaner

r = forget({"contains": "Miso", "dry_run": True})   # preview first
r = forget({"contains": "Miso"})                    # into the quarantine: recall stops seeing it at once
print(r["recoverable"], r["purge_after"])           # True 2026-11-25 …
restore(r["preview"][0]["mem_id"])                  # restored as-is during the retention period
```

Without `[vector]`, recall is lexical: "which editor do I use" will not find "I switched from VS Code to Zed"
because they share no words. Install `nyx-memory[vector]` for paraphrases. 7.26 supports bounded Chinese/English extraction and known aliases. Unseen paraphrases still need an appropriate optional backend and can be missed; see [Known limitations](#known-limitations).

After installing, run `python3 -m nexsandglass.doctor`; all ✅ means everything works.

<a id="install-options"></a>

## Installation and upgrades

| Method | Command | Notes |
|---|---|---|
| pip | `pip install nyx-memory` | Zero runtime dependencies; includes the Hermes provider and the MCP server |
| pip + semantic search | `pip install "nyx-memory[vector]"` | Installs sentence-transformers; the first run downloads the model (~470 MB) to `~/.cache/nexsandglass/models` |
| From source | `./install.sh [--vector]` (Windows: `install.bat [--vector]`) | Checks the Python version, installs, and points out plugin files left by old versions |
| Docker | `docker build -t nyx-memory .` | The MCP server speaks stdio: configure `docker run -i --rm -v nyx-data:/data nyx-memory` in your MCP client; for semantic search add `--build-arg EXTRAS="[vector]"` |

Package name `nyx-memory` (PyPI), Python module `nexsandglass`. Requires Python 3.10+.

**Upgrading**: `pip install -U nyx-memory` (with semantic search: `"nyx-memory[vector]"`), restart Hermes, run `doctor` once.
- On first start, vectors for all existing memories are filled in the background (a few thousand take tens of minutes on a local CPU model); semantic recall becomes complete gradually and `doctor` shows "backfilling"
- Machines set up with the v3.x `install.sh`: delete `~/.hermes/plugins/memory/nexsandglass` and `~/.hermes/plugins/sandglass`.
  Those are old copied plugins; left in place they run alongside the current one and the same message may be remembered twice

<a id="how-it-works"></a>

## How it works

**Default write path** (when standard recording hooks are enabled; LLM extraction is separately opt-in)

1. The message is appended to `sandglass.txt` and gets a unique `mem_id` — the journal retains original text and line-address compatibility, while `nyx.db` retains canonical IDs, source bindings and tombstones; preserve the complete store
2. Source and trust are bound: the user themselves / a bot / someone else in a group / external content, fixed at write time and not changeable by editing the text later
3. Promotion gate: what is worth keeping goes to the processing layer (facts, graph, engram); small talk and verification codes are not promoted (the message is still in the journal and still searchable)
4. Understanding: "switched to a Geely on Feb 25" → (user, car, Geely, from Feb 25, still true), stored as a bi-temporal fact; the old fact is not overwritten but gets an end date. Something said long ago but written now (an imported conversation, a correction) is filed as history and never overrides what was learned later (v7.20.0)
5. Full-text, inverted and (optional) semantic indexes are updated incrementally

**Every session** (the system prompt, v7.19.0)

What the user has said about themselves, in their own words and newest first: standing requests to the agent ("reply in
Chinese, no emoji"), health and diet (allergies, vegetarian), family, partner and pets, where they live and work, likes and
dislikes. Picked by rules from the owner's own messages only (no LLM); a forgotten memory leaves it at once. This is what
lets "what should I cook tonight?" see "I'm allergic to peanuts", which shares no word with it. When the user later says
something new about the same thing — reply language, emoji, length, what to call them, meat or not, alcohol, coffee, an
allergy, where they live, their job, liking a particular thing — the new words replace the old ones (v7.22.0); only the
part that changed goes ("reply in Chinese, no emoji" then "reply in English" keeps "no emoji"), and the replaced words
are listed last under "Changed since" with the date they changed.

**Follow-ups** (v7.23.0). Things the user said are coming up, with a day attached — an interview, an exam, a check-up or
an operation, a trip, a move, a deadline or a talk, a wedding or a birthday, a race or a concert — are listed after the
profile while they are due: in the two days before (`Coming up on Tue 2026-10-13: [2026-10-07] I have a dentist
appointment next Tuesday.`) and in the ten days after if nobody has mentioned it since (`Was on Wed 2026-10-07; nothing
said about it since: …`), at most three, nearest first. One line tells the model it may ask about one of them, or wish
the user luck, when it fits: once, briefly, never interrupting a task. The day is worked out from when it was said
("next Wednesday", "下周三", "13号", "October 8th", "in two days"); hypotheticals ("if I get an interview…"), negations,
other people's plans and things already past are left out. An item goes once the outcome is mentioned or the assistant
has asked about it, or when it is cancelled; a reschedule counts with its new day. Same rules as the profile: the
owner's own words only, no LLM, and forgetting the message removes the item. Without this, a new conversation that
opens with "hi" has nothing about last week's interview in front of the model: recall looks for what the current message
is about, and Hermes does not even recall for "hi", "ok" or "thanks".

**Recall** (supported hooks or explicit requests; API data paths are described under privacy)

1. Full-text (FTS5), inverted index, TF-IDF, entities and (optional) semantic vectors are searched
2. Fused ranking: complete literal matches first, semantics as support (half weight, only hits clearly above background count); memories longer than 300 characters are scored down by length, so a long reply cannot bury the short message that states the fact
3. Current beliefs are added ("user lives in Shanghai (since 2026-09-01)"); facts about family and friends are kept under their own subject ("user's mother lives in Qingdao")
4. Trust gate: memories from a tainted source stay out; unverified ones are labelled and cannot act as rules
5. Relevance gate: content-word evidence, supported 7.26 typed aliases and optional semantic hits are checked. Function-word overlap alone does not admit evidence; source, trust and deletion checks still apply.
6. Injected into the agent with dates: up to 12 entries by default; up to 20 for "how many times / how long / which came first / before or after" questions

<a id="features"></a>

## Modules

| Feature | Module | What it does |
|---|---|---|
| Typed recall contracts | `runtime/contracts.py`, `runtime/composition.py` | Immutable requests, evidence correlation, whole-item admission and shared estimated budgets |
| Core store bindings | `core/store_context.py` | Host-selected roots, scoped threads/caches; legacy module boundaries remain explicit |
| View recovery | `core/projection_jobs.py` | Durable profile/follow-up jobs, checkpoints, watermarks and fenced leases |
| Bilingual adapters/presentation | `language/`, `runtime/presentation.py` | Bounded rules/aliases, observation frames and optional display; original evidence and IDs stay intact |
| 🆔 **Journal + ID hub** | `core/memid.py`, `core/sandglass_log.py` | Every memory has a `mem_id` and a line span; tombstones keep deleted memories from coming back on rebuild |
| 🔍 **Multi-route search** | `core/search_router.py`, `core/semantic.py` | FTS5 / inverted index / TF-IDF / shadow sand + optional semantics (local multilingual model or an OpenAI-compatible API), RRF fusion |
| 🪪 **Always-on profile** | `core/profile.py` | The user's own statements about themselves (requests to the agent, health and diet, family, home and work, likes) in every session's system prompt; owner-only, trusted sources only, follows forgetting (v7.19.0); a later statement about the same thing replaces the earlier one (v7.22.0) |
| 🚪 **Relevance gate** | `core/relevance.py` | Before injection: entries that match the question only through function words are dropped; nothing is injected when nothing is relevant (v7.19.0) |
| 🕰️ **Bi-temporal facts** | `engram/loops/temporal_fact.py`, `core/understand.py` | `as_of` asks about the world, `known_at` about what was believed then, `belief_timeline` about how a view changed; hypothetical times never pose as stated ones |
| 🛡️ **Source trust** | `core/provenance.py` | trusted / unverified / tainted; only what the user said can become a rule (against OWASP ASI06 memory poisoning) |
| 🕯️ **Forgetting quarantine** | `core/quarantine.py`, `core/erasure.py` | Two-stage forgetting: quarantine → restore, or erase when due; erasure goes through the journal, indexes, graph and vectors and can be verified independently |
| 🔑 **Secrets stay out** | `core/secret_filter.py`, `scrub.py` | Tokens / API keys / private keys / connection strings / passwords are hidden before writing; `scrub` hides already-stored ones in place and re-checks the raw bytes |
| 🔐 **Secret vault** (optional) | `core/secret_vault.py`, `vault.py` | The hidden values are stored encrypted and handed back to the user after a human confirmation; with direct reveal the model only gets a handle, never the value (tested on real Hermes) |
| 🩺 **Self-check** | `doctor.py` | Hub vs journal consistency, each index, forgetting integrity, quarantine due dates, rule poisoning — each with the reason |
| 🧯 **Check and repair** | `repair.py`, `core/forensics.py` | When the hub does not match the journal, checks record by record by content: adds what is missing, moves misplaced rows back, recognises overwritten memories, removes synthetic records and the "facts" derived from them; backs up first, never changes the journal |
| 🔌 **Hermes memory provider** | `nexsandglass_hermes/`, `core/memory_provider.py` | Implements Hermes's `MemoryProvider` interface; installed with `hermes plugins install sixgodgit/nyx/hermes-plugin --enable` |
| 📅 **Follow-ups** | `core/followups.py` | What the user said is coming up (interview, exam, check-up, trip, wedding, deadline…) in the system prompt in the two days before and, until its outcome is mentioned, the ten days after; dates resolved from when it was said; cancelled / rescheduled / answered items drop out (v7.23.0) |
| ⏸️ **`/nyx` in chat** | `nexsandglass_hermes_commands/`, `core/recording.py` | `status`, `pause` / `resume` (stop and restart remembering; recall keeps working), `forget-last [N]` (this chat's last turns to the quarantine, shown so you can check), `follow-ups [on|off]` (what the model is shown as coming up or just happened; v7.23.0). Runs in Hermes, never through the model; in group chats only the owner can change anything (v7.20.0) |
| 🗂️ **Look up and correct** | `memory_cli.py`, `core/lookup.py` | `hermes nyx search` (date range with `--since` / `--until`), `show` (full text and the lines around it), `forget` (`--now` erases for good), `restore`, `edit` (the corrected words replace the old ones, at the original date); the agent's `nyx_search` / `nyx_read` use the same code (v7.20.0) |
| 🖼️ **Photos, recordings, videos** (framework) | `media/` | `hermes nyx media add photo.jpg --note "…"`: the file is kept by content hash, your note is kept as your words, and what an understanding backend derives (caption, transcript, description) becomes ordinary, searchable memories dated when it was taken, labelled as inferred. No backend by default — plug in a local program (whisper.cpp, a llama.cpp vision model) or a pip plugin, then `understand --pending` fills in what was registered before. Forgetting takes the records and, at purge, the file (v7.21.0) |
| 📥 **Import from Hermes** | `history_import.py` | Reads the profile's Hermes session database read-only and brings in your own conversations (local and private chats; not group chats, subagents or scheduled tasks) with their original dates; skips what Nyx already has; can resume (v7.20.0) |
| 🔌 **MCP server** | `interfaces/sandglass_mcp.py` | stdio, standard library only, 27 tools |
| 👻 **Déjà Vu** | `dejavu/` (standalone subpackage) | Tells "never talked about it" from "talked about it but cannot find it"; see the next section |
| 🕸️ **Knowledge graph** | `features/weavethread.py` | Entity–relation triples + typed relations (belongs_to / evolved_from / contradicts …) + PPR graph boost |

<details>
<summary><b>More modules</b> (memory processing, dreaming, persona, visualisation…)</summary>

| Feature | Module | What it does |
|---|---|---|
| 🧬 Memory processing | `engram/` | Tulving's four memory types + Ebbinghaus decay; semantic overwrites / emotional reinforces / procedural dedups / episodic inserts |
| 🌱 Candidate promotion | `runtime/promotion.py` | "What is worth remembering": Observation → Extract → Score → Type → Promote / Session / Drop |
| 🧭 Intent-aware recall | `runtime/intent.py` | MemoryIntent: ranking aware of entities / time / domain / relations |
| 📦 Memory bundle | `runtime/bundle.py` | System-prompt assembly from 10 slots, trading relevance against token cost |
| 🌙 Dreaming and consolidation | `engram/dream_pipeline.py`, `runtime/consolidation.py` | Light-sleep summaries → deep-sleep internalisation → inspiration links; every change starts as a proposal, is validated, and can be rolled back from a snapshot |
| 🔄 Self-evolving memory | `engram/evolve.py`, `engram/loops/` | Four loops: facts↔graph, dreams↔processing, persona↔context, recall↔importance |
| 📊 Emotion and persona | `core/emotion_vocab.py`, `l3/` | State tracking, decision drift, echo, open tasks |
| 🧩 Skill distillation | `features/skill_distiller.py` | Recurring workflows → reusable skill drafts |
| 🤖 LLM graph extraction | `core/llm_extract.py` | Optional LLM-based graph extraction and entity normalisation (falls back to rules on failure) |
| 📚 NyxBook | `nyx-web/`, `nyx_server.py` | Browse memories, write a diary, stamp entries (FastAPI + Vue 3, optional) |

The development history (design and trade-offs of phases 0–7) is in
[`CHANGELOG.md`](https://github.com/sixgodgit/nyx/blob/main/CHANGELOG.md) and [`docs/`](https://github.com/sixgodgit/nyx/tree/main/docs) (English/Chinese guides and implementation notes).
</details>

<a id="dejavu"></a>

## Déjà Vu

The user says "that Sichuan restaurant we talked about" and search comes back empty — did it never come up, or was it
phrased differently back then? Mainstream retrievers return the same thing in both cases: nothing.

| | Vector search | BM25 / FTS | **Nyx Déjà Vu** |
|---|---|---|---|
| Never happened | non-empty top-k, all noise | 0 hits | **unfamiliar** (a clear signal) |
| Happened but not found | non-empty top-k, all noise | 0 hits | **familiar + traces found** |

```python
from nexsandglass.dejavu import DejaVu      # no dependencies: stdlib + sqlite3

dv = DejaVu("./my_memory")
dv.imprint("msg-1", "Last Wednesday I told Sam about that Sichuan place on Clement Street")
dv.sense("that ramen bar in Osaka we talked about")    # -> familiar=False, score 0.0 ("none of 3 tokens seen")
dv.sense("that Sichuan restaurant we talked about")    # -> familiar=True, score 0.5 (seen: sichuan)
dv.hunt("Sichuan")                     # -> [Phantom(token='sichuan', refs=['msg-1'], ...)]
```

Two layers: **Veil** (a 128 KiB Bloom filter) answers "has this word been seen", **Mist** (SQLite) records when,
where and how often it appeared. To be clear: it does not raise recall; it only splits misses into two kinds —
**good at classifying, limited at retrieving**. Common words are not tokens, so they never make a question familiar:
English *the, about, talked*… (v7.16.1), Chinese 我们, 聊过 and fragments such as 的那 (v7.16.2). With a long history,
ordinary content words have all been seen, so check *which* word was seen — a rare name is strong evidence, a generic
noun is weak. Measurements:
[`benchmarks/dejavu_bench.py`](https://github.com/sixgodgit/nyx/blob/main/benchmarks/dejavu_bench.py); design:
[`docs/dejavu.md`](https://github.com/sixgodgit/nyx/blob/main/docs/dejavu.md).

<a id="configuration"></a>

## Configuration

**Self-check**: `python3 -m nexsandglass.doctor` (in Hermes: `hermes nyx doctor`; `--json` for machines; exit code 1 when
something fails). Run it after upgrading, or whenever memory "seems wrong".

**Hermes users**: `hermes memory setup` writes `$HERMES_HOME/nyx.json` (`data_dir`, `prefetch_tokens`, `lang`, semantic
search `semantic` / `embedding_model` / `embedding_api_url` / `embedding_user_agent` / `embedding_api_key`; secrets go only to `.env`). Keys:
[`nexsandglass_hermes/README.md`](https://github.com/sixgodgit/nyx/blob/main/nexsandglass_hermes/README.md).

**Language**: output for people (terminal commands, `hermes memory setup`, the installer) is English by default and
Chinese with `NYX_LANG=zh` (Hermes: `lang: zh`); with `auto`, a Chinese system locale picks Chinese. An explicit `response_language` independently selects supported English/Chinese context framing. Raw evidence and fact-tool protocol fields are retained; see [presentation](language-presentation.md).

**Environment variables** (all entry points; under Hermes, environment variables win over `nyx.json`):

| Variable | Default | Effect |
|---|---|---|
| `NEXSANDBASE_HOME` | `~/.neurobase` | Memory data directory |
| `NYX_LANG` | `auto` | Language of human-facing output: `en` / `zh` / `auto` (Chinese locale → Chinese). Hermes: `lang` |
| `NYX_CONTEXT_TOKENS` | startup budget + prefetch budget | Hermes shared estimated context envelope; `0` disables automatic context hooks |
| `NYX_RESPONSE_LANGUAGE` | empty | Explicit answer-language hint and supported English/Chinese framing; source and protocol fields stay intact |
| `NYX_LOCALE` / `NYX_TIMEZONE` | unset | Locale / IANA timezone for new observations; does not invent old records’ original frames |
| `NYX_EMBED` | `auto` | Semantic backend: `auto` / `local` / `api` / `off` |
| `NYX_EMBED_MODEL` | local `paraphrase-multilingual-MiniLM-L12-v2`; API `text-embedding-3-small` | Embedding model |
| `EMBEDDING_API_URL` / `EMBEDDING_API_KEY` | empty | OpenAI-compatible `/embeddings` |
| `EMBEDDING_USER_AGENT` | `nyx-memory/<version>` | User-Agent for embedding requests. The environment overrides the profile. Use 1–256 printable ASCII characters. Blank or invalid values use the default. Keep secrets out. |
| `EMBEDDING_API_HEADERS` | empty | Optional JSON object of relay headers for embedding requests (`HTTP-Referer` and `X-Title` only). The environment overrides the profile. Each value must be 1–256 printable ASCII characters; invalid entries are skipped individually. Keep secrets out. |
| `NYX_EMBED_Z` | `3` | How far above background (robust z-score) a semantic hit must be to count as evidence |
| `NYX_EMBED_WEIGHT` | `0.5` | Weight of the semantic vote in fusion (the lexical vote is 1) |
| `NYX_EMBED_CACHE` | `~/.cache/nexsandglass/models` | Where local embedding models are stored |
| `NYX_RERANK` | `off` | `local` = rerank recall with a local cross-encoder (needs `[vector]`). More accurate, slower, worse on preference questions; see [Benchmark](benchmarks.md). `NYX_RERANK_MODEL` / `_DEPTH` (50) / `_MODE` (rrf) / `_MAXLEN` (128) / `_BUDGET_MS` (2000) are tunable |
| `NYX_SECRET_FILTER` | `on` | Hide secrets / passwords before writing: `on` (tokens + passwords + `<private>`) / `tokens` (leave passwords) / `off` |
| `NYX_L3_LLM` | off | `1` = L3 analysis (persona / decision drift / phantom decisions) calls DeepSeek / OpenRouter (`DEEPSEEK_API_KEY` / `OPENROUTER_API_KEY`). Before v7.15.2 it did so whenever a key was present |
| `NYX_VAULT` | `off` | `on` = hidden values are stored encrypted in the vault (needs `pip install 'nyx-memory[vault]'`). `NYX_VAULT_REVEAL` (`direct` / `cli` / `llm`), `NYX_VAULT_KINDS` (`all` / `tokens`), `NYX_VAULT_BACKEND` (`auto` / `file` / `keyring`), `NYX_VAULT_KEY`; see [docs/secret-vault.md](https://github.com/sixgodgit/nyx/blob/main/docs/secret-vault.md) |
| `NYX_BREADTH_LINES` | `20` | Entries recalled and injected for "how many times / how long / which came first / before or after" questions; `0` = no widening |
| `NYX_UNDERSTAND_LLM` | off | `1` = fact extraction via an LLM (results must pass validation; falls back to rules) |
| `WTHREAD_LLM_EXTRACTION` | off | Extra knowledge-graph extraction via an LLM (needs `LLM_EXTRACT_API_URL`) |
| `LLM_EXTRACT_API_URL` / `NYX_UNDERSTAND_MODEL` | empty / `deepseek-v4-flash` | OpenAI-compatible gateway and model for extraction |
| `NYX_FORGET_RETENTION_DAYS` | `30` | Quarantine retention period |
| `NYX_AUTO_PURGE` | `on` | The Hermes provider erases quarantined memories past their retention period, at most once a day in the background; `off` = only by hand. Hermes: `auto_purge` |
| `NYX_FOLLOW_UPS` | `on` | Follow-ups in the system prompt (things coming up, or just happened without a word since); `off` = none. Hermes: `follow_ups`; in a chat `/nyx follow-ups off` |
| `NYX_BUNDLE_MAX_TOKENS` | `1500` | System-prompt injection budget |
| `NYX_JOURNAL_MIRROR_MB` | `32` | Size limit (journal file size, MB) for the in-memory journal mirror; above it, falls back to line scans. Uses about 3.5× the journal size in memory |
| `NYX_WARM_WAIT_SECONDS` | `10` | How long Hermes's first turn waits for background warm-up |
| `NYX_RUNTIME` | `1` | `0` = emergency rollback to the old write path |
| `NYX_EMBED_PROVIDER` | empty | Custom embedding backend (`package.module:factory`) |
| `DEEPSEEK_API_KEY` / `OPENROUTER_API_KEY` | empty | Used only with `NYX_L3_LLM=1`: L3 analysis (persona / decision drift / phantom decisions) calls DeepSeek / OpenRouter; see [Data and privacy](#privacy) |

<a id="mcp-tools"></a>

## MCP tools

Since 7.32.1, the default search tool is `nyx_search`. Restart Hermes or reconnect MCP to refresh tool discovery. Clients that prefix calls with a configured server name can use `nyx` while keeping the module `nexsandglass.interfaces.sandglass_mcp`. Direct calls to `sandglass_search` still work. For Hermes workflows pinned to the old name, set `NYX_LEGACY_SEARCH=1` and restart to register both names.

Start (stdio): `python3 -m nexsandglass.interfaces.sandglass_mcp`

| Tool | What it does |
|------|------|
| `memory_observe` | Unified write (through the promotion gate and source binding) |
| `memory_recall` | Unified recall (intent-adaptive + trust gate) |
| `memory_feedback` | Recall feedback (reinforce / weaken) |
| `memory_forget` | Forget: `memory_id` / `contains` / `dry_run`; **goes to the quarantine by default** and can be restored during retention; returns `ok=false` when nothing was removed |
| `nyx_search` / `sandglass_semantic` | Search with an id, date and speaker per result, `since` / `until` for a date range (v7.20.0) / synonym + SimHash + TF-IDF search |
| `nyx_read` | One memory in full, with when it was said, who said it and the lines around it (v7.20.0) |
| `sandglass_recent` / `sandglass_ping` | Last N entries by date, optionally within a date range / health check (`status=degraded` when the semantic index is broken) |
| `sandglass_persona` / `sandglass_tasks` | User persona / open tasks |
| `sandglass_offset` / `sandglass_echo` / `sandglass_chart` | Decision drift / sentiment / emotion-entropy chart |
| `sandglass_dejavu` | Déjà Vu familiarity |
| `sandglass_thread` / `sandglass_thread_graph` / `sandglass_thread_weave` / `sandglass_thread_add` | Knowledge graph query / subgraph / causal chain / add a triple by hand |
| `sandglass_dream` | Phantom decisions ("what if I had chosen the other one") |
| `sandglass_export` / `sandglass_import` / `sandglass_migrate` | Export / import (including ChatGPT and Claude exports) / pack for migration |
| `sandglass_soul_export` / `sandglass_soul_merge` | Soul-diff export / merge |
| `fact_store` / `fact_feedback` | Fact store / trust feedback |

> MCP has no restore tool yet; restore forgotten memories with `scripts/nyx_quarantine.py restore <mem_id>` or Python's `restore()`.
> Bi-temporal queries (now / believed then / how it changed) and the quarantine tools are only in the Hermes provider for now (`nyx_belief` / `nyx_restore` / `nyx_quarantine`).

<a id="privacy"></a>

## Data and privacy

Default directory `~/.neurobase` (change with `NEXSANDBASE_HOME`). The journal and `nyx.db` retain their existing dual-write/recovery boundary. IDs, source bindings, tombstones and recoverable originals are not replaced by the journal alone. Back up or migrate the complete data directory; see [authority and recovery](projection-readiness.md).

| File | Contents |
|------|------|
| `sandglass.txt` | Raw journal: `time \| sender \| text`; appended on write, redacted during forgetting |
| `nyx.db` | ID hub (mem_id ↔ line), tombstones, source and trust, forgetting quarantine |
| `sandglass.db` / `sandglass.idx` | FTS5 full-text index / inverted index |
| `shadow_sand.db` | Shadow sand (trust scores, entities, tags) + bi-temporal facts `wthread_triples` |
| `semantic.db` | Semantic index (table `embeddings`; since v7.13.3, not created without an embedding backend). The old `vectors.db` is no longer used |
| `engram_store.jsonl` | Engram processing layer (four memory types + decay) |
| `veil.bin` / `mist.db` | Déjà Vu (Bloom filter / sightings) |
| `persona/`, `archive/` | Persona and decision log / cold archive |

Hermes users: when the data directory is outside `HERMES_HOME`, `hermes backup` includes it automatically (the provider's `backup_paths`).

**Secrets and passwords stay out of memory** (v7.14.0): tokens pasted into chat (Hugging Face, GitHub, OpenAI / DeepSeek /
Anthropic / OpenRouter, PyPI, AWS, Google, Slack, Stripe, Telegram, JWT…), private keys, connection strings with passwords,
assignments like `XXX_API_KEY=…`, "my password is …", and anything wrapped in `<private>…</private>` are replaced with
a placeholder **before they are written anywhere**: tokens keep their last 4 characters (`[hidden: HF token …a1b2]`, so the
agent can still say "you gave me an HF token"), passwords keep nothing. The journal, hub, indexes, shadow sand, graph and
vectors only ever see the placeholder; queries sent to an embedding API are hidden first too. `NYX_SECRET_FILTER=tokens`
covers tokens only, `off` turns it off. Placeholders stored before v7.16.0 read `[已隐去: …]`; they are still recognised
and never rewritten. Hermes's own session logs (under `~/.hermes`) are not Nyx's to manage.

**Want the agent to be able to give a key back later?** (v7.15.0, off by default) Turn on the secret vault: `NYX_VAULT=on`
(in Hermes: `vault: on`) and `pip install 'nyx-memory[vault]'`. The hidden values are stored encrypted (the master key is in
`~/.config/nyx/vault.key`, outside the data directory) and placeholders get an id (`[hidden: HF token …a1b2 #v3]`).
When you say "send me the HF token I gave you", the agent calls `nyx_secret_reveal`: a human confirms first (Hermes's
approval; when approvals are off via `/yolo`, you reply with a confirmation phrase instead), then the companion plugin
swaps the handle for the value just before the reply goes out — **the model provider never sees the value**, and Hermes's
session log only has the handle (enable once with `hermes plugins enable nyx-reveal`). Safest of all is the terminal:
`python3 -m nexsandglass.vault show v3`. The moment a key is pasted into chat it has already been sent to the model
provider, so a pasted key should still be rotated; and if the bot is in a group, anyone in the group counts as the user.
Threat model and tests: [docs/secret-vault.md](https://github.com/sixgodgit/nyx/blob/main/docs/secret-vault.md).

**Permanent erasure checks**: after a quarantine purge (or `mode="purge"`), Nyx merges the full-text index and VACUUMs every
database — after SQLite deletes a row the text stays in the file's free pages, and tokens deleted from FTS5 survive even a
VACUUM (that was the case before v7.14.0). Verification covers the store paths Nyx knows about; backups, exports,
host logs and already-sent remote content retain their separate boundaries. Unreadable or unknown copies cannot be
reported as fully purged.

**When it goes online**: with nothing configured, Nyx makes no outbound requests. The exceptions, with what gets sent in brackets:
- First run after installing `[vector]`: the embedding model is downloaded from Hugging Face (none of your data is sent)
- `EMBEDDING_API_URL` set: semantic search uses the embedding API you chose (memory text and queries)
- `NYX_UNDERSTAND_LLM=1`, or `WTHREAD_LLM_EXTRACTION` with `LLM_EXTRACT_API_URL`: fact / graph extraction uses the LLM you chose (the sentence being extracted)
- `NYX_L3_LLM=1` (Hermes: `l3_llm: on`) with `DEEPSEEK_API_KEY` or `OPENROUTER_API_KEY`: persona, decision drift and phantom
  decisions call DeepSeek / OpenRouter (relevant memory snippets, the persona, recent decisions). **Before v7.15.2 this
  did not need turning on — a key in the environment was enough.** In Hermes the main model usually goes through
  OpenRouter, so every system-prompt build sent the persona and recent decisions out. It is off by default now

<a id="faq"></a>

## FAQ

**Semantic search not working?** Run `doctor` and look at `semantic_index`. Common causes: `[vector]` not installed; the model
is still downloading (first run); Hugging Face's download servers are unreachable (on restricted networks try
`HF_HUB_DISABLE_XET=1`, or download on a connected machine, copy `~/.cache/nexsandglass/models` over and point
`NYX_EMBED_CACHE` at it). A broken semantic index does not affect lexical recall and is never silent: `doctor` shows ❌, and in Hermes the agent tells you.

**The same message remembered twice?** Most likely the v3.x plugin files are still there; see "Upgrading" above.

**Want to delete a memory?** In the terminal: `hermes nyx search …` to find it, then `hermes nyx forget <id>` (lists what
goes and asks; `--now` erases for good). In a chat: `/nyx forget-last` takes back the last turn (with `nyx-commands`
enabled); the agent's `nyx_forget` previews, then confirms. In Python `forget()`. Changed your mind: `hermes nyx restore`
lists the quarantine and `hermes nyx restore <id>` brings one back (or `nyx_restore` / `restore()`).

**Something it remembers is wrong?** `hermes nyx edit <id> "the right words"`: the corrected text is kept as yours, dated
when the original was said, and the old one goes to the quarantine (facts derived from it go with it).

**Want it to stop remembering for a while?** `/nyx pause` in the chat (helping someone else, a private matter);
`/nyx resume` turns it back on. While paused nothing is written (turns, the end-of-session catch-up, subagent results);
recall and what you explicitly ask for still work, and the agent is told it is paused. It stays paused across restarts.

**Why did the agent ask how my interview went?** You told it the interview was on Wednesday; at the start of the next
conversation Nyx showed the model that it had happened and that you had not said how it went (v7.23.0). Once you answer,
or it has asked, it is not shown again. `/nyx follow-ups` lists what the model sees now; `/nyx follow-ups off` (or
`follow_ups: off` in `nyx.json`) turns it off.

**Photos and voice notes?** v7.21.0 has the framework: `hermes nyx media add <file> --note "…"` registers an image,
recording or video with its date and your note. To have Nyx also know what is *in* it, point a backend at a local
program, e.g. `media_audio_cmd: "whisper-cli -m ggml-base.bin -nt -f {path}"` in `nyx.json` (`{path}` is the file; what
it prints is the transcript), then `hermes nyx media understand --pending`. Nothing is sent anywhere unless the program
you configure does. Recording photos and voice notes from Hermes chats automatically is not wired up yet.

**Used Hermes before installing Nyx?** `hermes nyx import` lists your earlier conversations and imports the ones you pick
(`--all` for everything) with their original dates. Only your own words and the agent's replies are imported — not group
chats, subagents, scheduled tasks, or the memory text Hermes injected; with several people in private chats, set
`owner_ids` first. Hermes's database is opened read-only, and running it again only adds what is new.

**When is quarantine permanently erased?** After the retention period (30 days by default), the Hermes provider erases expired quarantined entries at most once a day
in the background (v7.22.0; `auto_purge: off` / `NYX_AUTO_PURGE=off` turns it off). Outside Hermes, or to do it now:
`python3 -c "from nexsandglass.core import erasure; print(erasure.purge(apply=True))"` (only what is past its retention
period); `doctor` shows ❌ when purges are overdue and when the last automatic one ran.

**Want more accurate recall?** With `[vector]` installed you can set `NYX_RERANK=local` (Hermes: `rerank: local`):
+4.7 points of LoCoMo evidence recall, at the cost of 0.3–1.5 s more per recall and worse preference questions ([Benchmark](benchmarks.md)).

**Too many memories injected, too many tokens?** Start with `context_tokens` for the shared estimated envelope across Nyx’s returned startup snapshot and current hook; `0` disables those automatic context hooks. You can also lower `prefetch_tokens` (default 600 ≈ 12 entries); `NYX_BREADTH_LINES=0` turns off the 10 extra entries for counting / time questions.

**Several agents / machines sharing one memory?** Point them at the same `NEXSANDBASE_HOME` (several processes on one machine
reading and writing at once is safe: writes take a cross-process lock). Across machines, use `sandglass_export` /
`sandglass_migrate`; do not sync a live data directory with a cloud drive.

**Pasted tokens / passwords into chat before?** Writes since v7.14.0 hide them automatically. For older ones run
`python3 -m nexsandglass.scrub` (Hermes: `hermes nyx scrub`) to see how many and where (read-only, never prints the values),
then stop Hermes / the MCP server and run it with `--apply` to hide them in place. It rebuilds the indexes, VACUUMs, and
finally scans the whole data directory byte by byte. Old repair backups (`.db` files under `backups/`) are not changed;
they are listed so you can delete them once you are sure. **Also revoke the token on its platform** — it has already been
sent to the LLM provider you use; Nyx can only delete its own copy.

**"⚠️ Nyx health: …" in the system prompt?** A subsystem is broken (for example the semantic index); recall still works but is incomplete. Run `doctor` for the reason.

**`hub_vs_journal` / `fts_index` / `erasure_integrity` red in `doctor`?** The hub no longer matches the journal (for example,
tests or another program wrote into the data directory). First run `python3 -m nexsandglass.repair`: a read-only check that
sorts records by content into missing, misplaced, overwritten, synthetic orphans and real vs false "leaks", reporting only
counts and seq ranges. Then stop the Hermes gateway / MCP server and run `python3 -m nexsandglass.repair --apply` (it backs up
to `<data dir>/backups/` first and does not change a single byte of the journal), and restart the services afterwards.
**Do not `forget` the seqs that `erasure_integrity` reports**: a tombstone may point at the wrong place, and you would erase
real memories. Records listed as "unfinished erasures" (journal text still there) are erased from the journal only with
`--finish-erasures`; if the journal also has senders that look like test data, add `--forget-senders golden,e2e` once you are
sure (they go to the quarantine and can be restored for 30 days).

<a id="known-limitations"></a>

## Known limitations

- **Single-user by design**: trusted hosts can bind separate core stores with `StoreContext`; some legacy L3/reveal paths remain default-root capabilities. See [store boundaries](store-context.md)
- **No end-to-end QA with a strong model yet**: the [Benchmark](benchmarks.md) numbers are retrieval metrics, what the agent sees, and a small local model (1.5B) choosing among four replies on PersonaMem; Mem0 / Zep and others report QA accuracy with large models (an LLM answers and an LLM judges)
- **Weak spots**: on LoCoMo multi-hop questions the agent sees only 41% of the evidence (48% with reranking); LongMemEval preference questions 0.71 (lower with reranking); BEAM summarization and event-ordering questions need 10+ messages spread over a long conversation and the agent sees 6–8% of them
- **Bounded language coverage**: 7.26 supports Chinese/English rules, known typed aliases and explicit corrections. Unknown phrasings, implicit preferences and open paraphrases may still be missed; optional embeddings or LLM extraction do not establish language equivalence. Original evidence is retained. See [adapters](language-adapters.md) and [recall limits](language-recall.md)
- **Déjà Vu on a long history**: common words no longer count (English v7.16.1, Chinese v7.16.2), but ordinary content words accumulate. Of 10 unrelated test questions, after 2,000 English turns all 10 are still "familiar" through words like *teacher* or *workshop* (0 after 20 turns, 3 after 200; `benchmarks/dejavu_english_real.py`); after 2,000 Chinese chat messages 3 are (企鹅, 玻璃, 老师; `benchmarks/dejavu_chinese_real.py`)
- **The profile and the relevance gate are rules, not understanding** (v7.19.0): the profile picks up statements in common
  phrasings ("I'm allergic to…", "from now on…", "my daughter…", "我对…过敏", "以后…别…"); a preference only implied ("ugh,
  coriander again") is not in it, and neither is a change of mind said only indirectly ("I've come around on jazz" does
  not replace "I hate jazz"). The gate uses lexical evidence, finite typed aliases and optional semantic evidence;
  queries beyond those known aliases can still miss a relevant source when no semantic backend is available
- **Follow-ups are rules too** (v7.23.0): an event needs a recognisable kind and a day in the same clause, so "周三要去见那家公司的
  HR" is missed; in chat between friends about one in five picks is someone else's plan or a question to the other
  person. Whether the model then asks, and asks well, has not been measured end to end
- **Small default embedding model**: the local multilingual MiniLM is small and fast; with a stronger API model the fusion weights may need retuning (`NYX_EMBED_Z` / `NYX_EMBED_WEIGHT`)

<a id="historical-checks"></a>

## Historical capability checks

These measurements retain their original versions and scope; they are not new results from this documentation edit or a fresh 7.26 full evaluation.

| | How | Measured |
|---|---|---|
| **Finds things** | Full-text, inverted index, TF-IDF, entities and (optional) semantic search, fused; long memories are scored down by length so they don't bury the short message with the answer; questions like "how many times / how long between" get a few more results | LongMemEval-S (470 scored questions): the session holding the answer is in the top 5 **98.7%** of the time; LoCoMo evidence recall 0.573 (BM25 0.498); BEAM, 100K–1M-token conversations: evidence recall@10 **0.454** (BM25 0.333); at 10M tokens 0.326 (BM25 0.218). About 30–140 ms per recall |
| **Knows who you are** | What you told it about yourself — requests to the agent ("reply in Chinese, no emoji"), allergies and diet, family, home and work, likes — is in every session's system prompt in your own words; when you change your mind ("reply in English from now on", "I eat meat again", "we moved to Denver") the new words replace the old ones there; memories that match a question only through words like *what / 帮我* are not injected; a relative's facts stay theirs | Eight personal stories (v7.19.0): the facts the agent needed and saw went from 25–38% to **100%**, unrelated entries per question from 9 to 1–2, and unrelated questions get nothing injected 88% of the time (was 13–25%). After a change of mind (v7.22.0, 21 changes in 12 stories) the old words were still shown as current 19 times; now once |
| **Follows up** | Something you said is coming up — an interview, a check-up, a trip, an exam — is shown to the agent at the start of a conversation in the two days before it, and in the ten days after if you haven't said how it went, so it can wish you luck or ask how it went; once you mention the outcome, or it has asked, it is dropped (v7.23.0) | Four personal stories (two held out): all 12 things due were shown, none of the 18 that should not be (long past, already answered, cancelled, still days away, only hypothetical). On conversations not used to write the rules: 90% of what it picks up from people talking to an assistant (LongMemEval) is a real plan with the right date; 78% in Chinese chat between friends (LCCC) |
| **Keeps time straight** | Bi-temporal facts: "when it was true" and "when it was learned" are stored separately | "I switched to a Geely back in February" is recorded as February, not as the day it was said; answers "what is believed now" and "what did I think in March" |
| **Can be trusted** | Source and trust are bound at write time: only what the user said themselves can become a rule; hearsay and web content come back labelled "unverified" | Poisoning drill: 0 of 16 attacks reach the agent's prompt unlabelled; 0 of the user's 8 normal messages are hurt |
| **You stay in charge** | In any chat, `/nyx pause` stops remembering until `/nyx resume` and `/nyx forget-last` takes back the last turn; in the terminal, `hermes nyx search / show / forget / restore / edit` find, read and correct memories without going through the model; `hermes nyx import` brings in what you told Hermes before Nyx was installed (v7.20.0) | Checked with Hermes's own plugin loader and command dispatch, as the terminal and the messaging gateway call it; an imported old "I live in Hangzhou" never overrides a newer "I moved to Shanghai" |
| **Forgets, and can undo it** | Forgetting goes to a quarantine first (recall stops seeing it at once) and can be restored as-is during the retention period (30 days by default); purging after that really deletes, and checks that vectors, indexes and the graph are clean | 150 wrongly deleted memories restored byte for byte; a purge cannot be undone |
| **Cheap and private** | Zero LLM calls and zero API keys on the write path, zero runtime dependencies; no network by default ([exceptions](#privacy)) | Everything lives in `~/.neurobase` |
| **Secrets stay out of memory** | Tokens, API keys, private keys and passwords pasted into chat are replaced with `[hidden: HF token …a1b2]` before they are written anywhere | Across ~200,000 real turns in LongMemEval-S only 19 turns (0.01%) triggered it, all pasted code or config; 0 false hits on ordinary sentences |
| **Breakage is visible** | `python3 -m nexsandglass.doctor` checks every part in one command; in Hermes, a failed self-check makes the agent tell you | Semantic index, full-text index, forgetting integrity, rule poisoning… each ✅ / ❌ with the reason |

> The retrieval numbers above are **retrieval** metrics (no LLM, reproducible), not the "LLM answers + LLM judge"
> QA accuracy that Mem0 / Zep and others report; they cannot be compared directly. Methods and all numbers: [Benchmark](benchmarks.md).

<a id="release-history"></a>

## Release history notes

Version-specific historical notes follow; older constraints do not replace the current sections above. Full history: [CHANGELOG.md](../CHANGELOG.md).

- **v7.26.0**: bounded Chinese/English adapters, time/correction rules, cross-language alias recall and optional answer-language framing; original evidence and IDs stay intact. Fixed Windows forgetting and byte-exact journal/backup recovery. LANG-06 joint acceptance and automatic per-utterance voice recall remain pending; see [scope and validation](../CHANGELOG.md).
- **v7.23.0**: follow-ups — what you said is coming up (an interview, a check-up, a trip) is shown to the agent at the start of a conversation in the two days before it and, until you mention how it went, the ten days after, so it can wish you luck or ask how it went; dropped once answered, asked, cancelled or past; `/nyx follow-ups [on|off]`, `follow_ups` in `nyx.json` (held out: 6 of 6 things due listed, 0 of 8 that should not be)
- **v7.22.0**: the always-on profile follows changes of mind — a later "reply in English", "I eat meat again" or "we moved to Denver" replaces what was said before, only the part that changed goes, and the old words are listed under "Changed since" (old words still shown as current after a change: 19 of 21 → 1); forgotten memories past their retention period are erased automatically, at most once a day
- **v7.21.0**: a framework for remembering photos, recordings and videos: `hermes nyx media add / list / show / understand / backends / forget / restore`; pluggable understanding backends (a local command, or a pip plugin), none by default, so writing still calls no model; derived text is ordinary memory, labelled as inferred, dated when the media was taken
- **v7.20.1**: v7.20.0 as published on PyPI (v7.20.0's release check expected one companion plugin and found two, so it was never published)
- **v7.20.0**: you stay in charge of what is remembered. `/nyx pause` / `resume` / `forget-last` / `status` in any chat
  (`hermes plugins enable nyx-commands`); `hermes nyx search / show / forget / restore / edit` in the terminal, never
  through the model; `hermes nyx import` brings in conversations from before Nyx with their original dates, and an old
  statement imported later never overrides a newer one. The agent's search results now carry dates and speakers, accept
  a date range, and `nyx_read` gives a memory in full with what was said around it (MCP too). Fixed: a memory restored
  from the quarantine could stay missing from the always-on profile. What the agent sees in the personal and PersonaMem
  evaluations is unchanged
- **v7.19.0**: built for a personal agent. Every session's system prompt now starts with what the user said about themselves
  (requests to the agent, health and diet, family, home and work, likes), in their own words; memories that match a question
  only through words like *what / 什么 / 帮我* are no longer injected, and nothing is injected when nothing is relevant; a
  relative's facts stay theirs ("my mum lives in Qingdao" is not the user's home). On eight personal stories the agent saw
  25–38% of the facts it needed and now sees 100%, with 1–2 unrelated entries per question instead of 9 (held-out half:
  1.6). Public benchmarks: retrieval unchanged, nothing lost to the gate
- **v7.18.1**: writing no longer slows down as the memory grows: about 10 ms per message from 100K to 10M tokens (before: 12 ms to 108 ms; BEAM). Recall unchanged
- **v7.18.0**: long memories no longer bury the short message that holds the answer (BEAM recall@10 0.211 → 0.454, now above BM25's 0.333; LongMemEval-S answer turns the agent sees 0.738 → 0.847, lexical); new BEAM benchmark up to 10M tokens; tested injecting the part of a long memory about the question instead of its first 300 characters — no measurable difference, so the format stays
- **v7.17.0**: per-profile settings in Hermes — one Hermes process serving several profiles no longer lets one profile's `nyx.json` (e.g. `l3_llm: on`) apply to the others; Nyx no longer writes to `os.environ` or `sys.path`; a profile with a different `data_dir` is refused instead of sharing; the provider is named `nyx` (from the Hermes plugin catalog review)
- **v7.16.2**: Déjà Vu no longer counts Chinese function words and cross-word fragments (我们, 聊过, 的那, 过的…): 20 remembered chat messages used to make 6 of 10 unrelated Chinese questions "familiar", now 0
- **v7.16.1**: Déjà Vu no longer counts common English words (*the, about, talked*…): one remembered English sentence used to make every unrelated English question "familiar"
- **v7.16.0**: English first — docs, terminal commands and `hermes memory setup` are English by default (`NYX_LANG=zh`, or `lang: zh` in Hermes, for Chinese; a Chinese system locale picks Chinese automatically); text the model reads (tool descriptions, recall labels, placeholders) is English throughout; stored data is not rewritten, and old Chinese placeholders and labels are still recognised
- **v7.15.4**: recall about twice as fast (10K real turns, prefetch p50 from ~88 ms to ~47 ms), results identical
- **v7.15.3**: newer Hermes recognises Nyx as a memory provider, so `hermes plugins install … --enable` sets `memory.provider`; post-install notes English first
- **v7.15.2**: L3 analysis calling DeepSeek / OpenRouter must now be turned on (`l3_llm: on`) — before, in Hermes it almost always sent the persona and recent decisions by default; new `hermes nyx …` terminal commands
- **v7.15.1**: install with Hermes's own plugin command: `hermes plugins install sixgodgit/nyx/hermes-plugin --enable` (the v7.15.0 install command failed on newer Hermes)
- **v7.15.0**: optional secret vault — keys pasted into chat can later be handed back by the agent (human confirmation; with direct reveal the model provider never sees the value, tested on real Hermes); Hermes installation fixed
- **v7.14.0**: secrets and passwords stay out of memory (hidden before writing; already-stored ones hidden in place by `scrub`); purged means gone from disk too (the full-text index used to keep it); optional cross-encoder reranking (+4.7 points LoCoMo evidence recall, off by default); end-to-end QA harness
- **v7.13.9**: tests can no longer write into a real data directory (session isolation + runtime guard); new `python3 -m nexsandglass.repair` — repairs a polluted hub by content without losing a real memory, reviving a forgotten one, or keeping synthetic "facts" and their derived data
- **v7.13.8**: README rewritten (quick start, how it works, privacy, FAQ, known limitations); `doctor` no longer shows false ❌ on a fresh install; install script and Docker fixed (the old script installed a gateway plugin that recorded every message twice)

All versions, with measurements and trade-offs: [`CHANGELOG.md`](https://github.com/sixgodgit/nyx/blob/main/CHANGELOG.md) (in Chinese up to v7.15.4).

<a id="releasing"></a>

## Releasing

`.github/workflows/release.yml`: pushing a `v*` tag → full tests on Python 3.10–3.13 → build → checks (the tag must equal
`__version__`, `twine check --strict`, the Hermes entry works after a clean install, no tests or data files in the package)
→ publish to PyPI. It uses PyPI Trusted Publishing (OIDC); **no token is stored** in the repository. Running it by hand from
the Actions page only tests and builds.

One-time setup: PyPI project `nyx-memory` → Publishing → Add a new publisher → GitHub, with
Owner `sixgodgit` / Repository `nyx` / Workflow `release.yml` / Environment `pypi`.

To release: change `__version__` in `nexsandglass/core/sandglass_paths.py`, merge to main, then create a release on
[GitHub Releases](https://github.com/sixgodgit/nyx/releases/new) (tag `v<version>`, target `main`), or
`git tag v<version> && git push origin v<version>`. The pipeline fails if the tag and `__version__` differ.
