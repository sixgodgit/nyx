# Benchmarks and reproducibility

[Back to README](../README.md) · [简体中文](benchmarks.zh-CN.md)

The public benchmarks and personal scenarios below are historical measurements of the stated versions. Original settings, failure cases, dataset licenses and reproduction commands are retained. They were not rerun for this README edit. Historical truncation experiments do not describe the current M1 whole-evidence budget policy.

For 7.26 bounded language adapters, time/corrections, alias recall and presentation regressions, see [adapters](language-adapters.md), [time](language-time.md), [recall](language-recall.md), [presentation](language-presentation.md) and the [current validation record](../PLAN.md). Implementer-authored synthetic regressions are not independent blind tests or evidence of model utilization.

[Personal scenarios](#personal-scenarios) · [PersonaMem](#personamem) · [BEAM](#beam) · [Prompt formatting (historical)](#prompt-formatting) · [LongMemEval-S](#longmemeval) · [LoCoMo](#locomo) · [Optional reranking](#reranking) · [Evaluation scripts](#scripts)

Every evaluation feeds each turn through the Hermes provider's real write path. The first two (v7.19.0) score what a
personal agent sees about its user; the three public benchmarks after them measure **retrieval** only (no LLM,
reproducible). Semantic search uses the default local model `paraphrase-multilingual-MiniLM-L12-v2`
(`pip install "nyx-memory[vector]"`).

Run reproduction commands from the repository root.

<a id="personal-scenarios"></a>

## Personal scenarios

 (`benchmarks/personal_eval.py`, stories in `benchmarks/personal_cases.py`; results in
`benchmarks/results/personal_eval.json`). Eight stories, four Chinese and four English, of one person and their agent
over 40 days: 300 turns of work and small talk, and in between a diet, an allergy, standing requests to the agent
("reply in Chinese, no emoji"), family, home and a move. A new session then asks 62 questions: personal ones ("what
should I cook tonight?", "I have a fever, what medicine can I take?"), two work ones, and 16 unrelated ones ("how far is
the Moon?"). Scored on what the agent sees — the session's system-prompt block plus that turn's injected memories.
Four stories were used while developing; four were held out until the end. Lexical (the default install).

| | Dev, v7.18.1 | Dev, v7.19.0 | Held out, v7.18.1 | Held out, v7.19.0 |
|---|---|---|---|---|
| Facts the agent needed and saw | 38% | **100%** | 25% | **100%** |
| Personal questions where it saw everything it needed | 33% | **100%** | 18% | **100%** |
| Unrelated entries injected per question | 9.0 | **0.8** | 8.6 | **1.6** |
| Unrelated questions with nothing injected | 25% | **88%** | 13% | **88%** |
| Characters injected per question | 721 | **89** | 742 | **204** |
| Assistant lines in the system-prompt block | 17 | **0** | 17 | **0** |
| Hard-coded lines in the block (not from this user) | 4 | **0** | 5 | **0** |
| A relative's fact recorded as the user's | 1 | **0** | 3 | **0** |

- Most of the gain is the always-on profile: 79% of the facts seen are seen there, without sharing a word with the question
- The stories and the profile rules were written together, with all eight stories in view; the held-out half is held
  out for the relevance gate and the attribution fix, less so for the profile rules. PersonaMem (next) is the
  independent check
- What is left (held out): common English verbs still let unrelated entries through — "Where do I work now?" brings 11
  "why does X work in staging…" messages, "How do I look after succulents?" brings 20 "I looked at it…" replies. The two
  work questions still bring generic chat about production and migrations, which may or may not help
- v7.20.0: every number above is unchanged. The block is 6 characters longer on average (634 → 640) because a relative's
  health ("my mum has diabetes", "my wife is pregnant") is now listed under family rather than under the user's health
- **Changes of mind** (v7.22.0). Four more stories (two held out) where the user later changes a standing request, their
  diet, home, the name they go by or a liking, plus the moves already in the first eight: 21 changes in all. Checked
  in the block's current part (the "Changed since" list does not count):

  | | Before (v7.21.0) | After | Held out, before | Held out, after |
  |---|---|---|---|---|
  | New words shown | 76% | **95%** | 56% | **89%** |
  | Old words still shown as current | 19 of 21 | **1** | 7 of 9 | **1** |
  | Facts the agent needed and saw (12 stories) | 93% | **98%** | 87% | **95%** |

  The remaining miss is an indirect change ("Honestly I've come around on jazz"). The first eight stories: every metric
  above unchanged, the block 46 characters longer (the "Changed since" list). PersonaMem: the block is identical on all
  589 questions and the proxy is unchanged (its changes of preference are told as stories, not stated)
- **Follow-ups** (v7.23.0). Four more stories (zh-fu-shenzhen and en-fu-denver for development, zh-fu-nanjing and
  en-fu-portland held out, written before the rules): over a month the user mentions things with a day attached, and
  the new conversation is on day 41. Each has three things that are due (an interview five days ago with no word since,
  a check-up tomorrow, a trade show today…) and four or five that are not (an exam a month ago, a check-up whose result
  was already told, a cancelled trip, a wedding next week, "if I get an interview next week…"):

  | | Dev | Held out |
  |---|---|---|
  | Things due that were listed | 6 of 6 | **6 of 6** |
  | Listed though they should not be | 0 of 10 | **0 of 8** |
  | Other lines in the section | 0 | 0 |

  In the twelve earlier stories one line appears ("my daughter's birthday is next month", some time this month); every
  other metric above is the same with follow-ups on or off, and the block grows only when something is due (about 600
  characters with three items). PersonaMem: 26 of 589 questions get one item ("a family road trip … next week") and the
  proxy is unchanged (0.396).

  Checked on conversations not used to write the rules: of user messages in LongMemEval-S, 0.41% yield an item, and of
  40 random ones 36 were a real plan of the user's with the right day; in LCCC (Chinese chat between friends) 0.17%, and
  31 of 40 — most misses are questions to the other person ("周六的马拉松有打算好好跑吗？") or other people's plans. Two earlier
  rounds of samples were used to fix rules (past tense, "every Saturday", "on a Saturday", "shopping trip"…); these
  numbers are from fresh samples drawn after that

<a id="personamem"></a>

## PersonaMem

 (`benchmarks/personamem_eval.py`; Jiang et al. 2025, "Know Me, Respond to Me", MIT; data not in the
repository: https://huggingface.co/datasets/bowen-upenn/PersonaMem-v1). 20 simulated users talk with a chatbot over many
sessions while their preferences change; 589 questions in the 32K-token split, each a user message mid-conversation and
four candidate replies, of which one fits this user best (recall what they shared, acknowledge the latest preference,
recommend in line with it, … 7 types). Nyx gets every turn up to the question through the real write path — not the
dataset's system messages, which describe the persona to the generator; a real agent never has them — and we take what
the agent would see. Results in `benchmarks/results/personamem.json`.

| | v7.18.1 | v7.19.0 |
|---|---|---|
| System-prompt block, median characters | 5,971 | **916** |
| Injected per turn, median characters | 3,737 | 3,685 |
| A local model picks the right reply, 200 questions (no memory: 0.370) | 0.425 | **0.445** |
| Zero-LLM proxy, all 589 questions (chance: 0.25) | 0.380 | **0.396** |

- The local model is Qwen2.5-1.5B-Instruct (llama.cpp, temperature 0). It reads only nyx's memory text, the user's
  message and the four replies; 200 questions spread evenly over the split. v7.19.0 against no memory: right on 21
  questions the model got wrong without memory, wrong on 6 it got right (sign test p = 0.006); v7.18.1 against no
  memory: 23 / 12 (p = 0.09). v7.19.0 against v7.18.1: 12 / 8 (p = 0.50) — no significant difference, with a block
  6.5× shorter
- By type the proxy rose on 4 of 7 (reasons behind a preference change 0.455 → 0.556, preference evolution
  0.182 → 0.236, facts the user shared 0.319 → 0.370, new scenarios 0.351 → 0.386) and fell on 3 (recommendations in line
  with preferences 0.509 → 0.382, suggesting new ideas 0.565 → 0.505, facts the user mentioned 0.706 → 0.471, 17
  questions). PersonaMem conversations open with the user introducing themselves, which the old block (the oldest ten
  messages) happened to hold, and the proxy counts shared words, so it favours the longer block. The model's answers show
  no such drop (recommendations 0.667 in both versions, new ideas 0.176 in both)
- v7.20.0: what the agent sees is identical to v7.19.0 on all 589 questions (proxy 0.396), apart from the block's entry
  count, which now counts memories instead of journal lines. One run on a heavily loaded machine differed on 19
  questions: a recall source that misses its time budget (1.5–3 s) is left out of that turn; a rerun matched exactly
- The proxy: for each reply, the words only it has; the share of them found in the memory text; the highest wins, ties
  count as a random pick
- Not comparable with PersonaMem scores reported elsewhere (TencentDB Agent Memory reports 48% → 76%): other models,
  other setups. Here a 1.5B model on a CPU, which also leans toward option (c); the point is the difference between
  versions


<a id="beam"></a>

## BEAM

 (`benchmarks/beam_eval.py`; Tavakoli et al., ICLR 2026, "Beyond a Million Tokens": 100 conversations of 100K
to 10M tokens, 10 question types, each question labelled with the messages that hold the answer; the 200 abstention
questions have no such messages and are not scored. Lexical only — the default install. The reference is plain BM25
over the same messages; results in `benchmarks/results/beam_retrieval.json`)

| Conversation length | Conversations | Messages each | nyx R@10 | BM25 R@10 | evidence the agent sees | recall p50 | write per message | disk |
|---|---|---|---|---|---|---|---|---|
| 100K tokens | 20 | 287 | **0.532** | 0.417 | 0.559 | 43 ms | 11 ms | 5 MB |
| 500K tokens | 35 | 1,087 | **0.494** | 0.368 | 0.515 | 54 ms | 10 ms | 23 MB |
| 1M tokens | 35 | 2,132 | **0.368** | 0.251 | 0.389 | 66 ms | 10 ms | 47 MB |
| 10M tokens | 10 | 20,870 | **0.326** | 0.218 | 0.350 | 149 ms | 12 ms | 500 MB |

| Question type (100K–1M) | Questions | nyx R@5 | BM25 R@5 | nyx R@10 | BM25 R@10 | evidence the agent sees |
|---|---|---|---|---|---|---|
| Contradiction resolution | 180 | **0.681** | 0.568 | **0.765** | 0.644 | 0.781 |
| Event ordering | 180 | **0.034** | 0.004 | **0.053** | 0.009 | 0.074 |
| Information extraction | 180 | **0.479** | 0.379 | **0.569** | 0.466 | 0.593 |
| Instruction following | 180 | **0.189** | 0.057 | **0.234** | 0.104 | 0.242 |
| Knowledge update | 179 | **0.678** | 0.445 | **0.770** | 0.588 | 0.791 |
| Multi-session reasoning | 180 | **0.384** | 0.212 | **0.483** | 0.305 | 0.529 |
| Preference following | 178 | **0.234** | 0.113 | **0.312** | 0.192 | 0.314 |
| Summarization | 172 | 0.034 | **0.044** | 0.064 | **0.078** | 0.079 |
| Temporal reasoning | 180 | **0.705** | 0.485 | **0.815** | 0.603 | 0.863 |
| **Overall** | 1609 | **0.382** | 0.257 | **0.454** | 0.333 | 0.476 |

- R@k = share of the labelled messages found in the top k; "evidence the agent sees" = among the entries injected into
  the agent (12, or 20 for "how many / how long / which first"); disk ≈ 10× the text written
- Writing one message takes about the same time however large the memory is: about 10 ms from 100K to 10M tokens
  (v7.18.1; in v7.18.0 it grew from 12 ms to 108 ms, so a 10M-token import took about 40 minutes, now about 4)
- Before v7.18.0 nyx recalled **less** than BM25 here (100K–1M R@10 0.211): BEAM messages average ~2,100 characters and
  long assistant replies outranked the short user message that states the fact. See the v7.18.0 changelog
- Summarization and event-ordering questions draw on 10+ messages spread over the whole conversation; no top-10 list
  covers that (BM25 neither). It is the weakest spot: the agent sees 6–8% of what those answers need
- This is retrieval; the BEAM paper reports LLM-judged answers, a different measure
- The relevance gate (v7.19.0) costs nothing here: evidence the agent sees is 0.476 before and after it (100K–1M).
  It does not help BEAM's 180 abstention questions either — none of them ends up with nothing injected: they are long
  English questions that share content words with the conversation, which a lexical gate cannot tell apart. Ranking is
  unchanged, so recall@k is identical to v7.18.1

<a id="prompt-formatting"></a>

## Prompt formatting (historical)

 (`benchmarks/beam_format_eval.py`, v7.18.0). Each injected
entry is a memory's first 300 characters. We tested the obvious alternative — for a long memory, the 300 characters that
cover the most words of the question — on the same recalled entries, 720 BEAM 100K–1M questions whose scoring points are
short facts. The scoring point appears within one injected entry:

| Question type | Questions | First 300 characters (kept) | Part about the question (tested) | Whole entries (reference) |
|---|---|---|---|---|
| Information extraction | 180 | 0.539 | 0.555 | 0.557 |
| Knowledge update | 180 | 0.781 | 0.781 | 0.797 |
| Multi-session reasoning | 180 | 0.310 | 0.314 | 0.349 |
| Temporal reasoning | 180 | 0.338 | 0.343 | 0.354 |
| **Overall** (characters injected) | 720 | 0.492 (4,358) | 0.498 (4,305) | 0.514 (21,165) |

Better on 18 questions, worse on 11 (sign test p = 0.26); at 10M tokens 0.498 vs 0.492. A local model
(Qwen2.5-1.5B-Instruct via llama.cpp, temperature 0) answering from the injected text alone, on 60 information-extraction
and 60 knowledge-update questions drawn at random, has the scoring point in its answer 0.336 of the time with the first
300 characters and 0.338 with the excerpt: 8 better, 8 worse. Even whole entries add only 2 points: on BEAM the fact is
usually in a short user message or early in a reply. So the format stays; recall ranking was the bottleneck.

<a id="longmemeval"></a>

## LongMemEval-S

 (`benchmarks/longmemeval_eval.py`, 500 questions, ~50 sessions / 490 turns each; session-level recall as
officially defined, the 30 abstention questions not scored; results in `benchmarks/results/longmemeval_s_retrieval.json`)

| Type | Questions | any in top 5 | all in top 5 | all in top 10 | answer turns the agent sees | lexical only, all in top 5 (v7.18) |
|---|---|---|---|---|---|---|
| Knowledge update | 72 | 1.000 | 1.000 | 1.000 | 0.944 | 0.931 |
| Multi-session | 121 | 0.992 | 0.793 | 0.901 | 0.804 | 0.711 |
| Single-session (assistant) | 56 | 1.000 | 1.000 | 1.000 | 0.982 | 0.982 |
| Single-session (preference) | 30 | 0.900 | 0.900 | 0.900 | 0.706 | 0.600 |
| Single-session (user) | 64 | 1.000 | 1.000 | 1.000 | 0.961 | 1.000 |
| Temporal reasoning | 127 | 0.984 | 0.779 | 0.866 | 0.804 | 0.772 |
| **Overall** | 470 | **0.987** | **0.881** | **0.932** | **0.862** | 0.826 |

v7.19.0 (lexical): ranking unchanged; answer turns the agent sees 0.847 without the relevance gate and 0.849 with it;
of the 30 abstention questions, 1 ends up with nothing injected (the gate keeps a median of 18 of 22 recalled entries:
the questions are long and share content words with the sessions).

"any in top 5" = at least one answer session among the top 5 recalled; "all in top 5" = when the answer is spread over
several sessions, the top 5 found all of them; "answer turns the agent sees" = of the turns the dataset marks as holding
the answer, how many are among the entries injected into the agent (12 by default, 20 for "how many / how long / which
first" questions) — the closest to whether the agent can answer (v7.13.7).

The semantic columns are the full v7.17.0 run. v7.18.0 (long memories scored down by length) was re-run with semantic
search on every 4th question (116 scored), both versions on the same stores: any in top 5 0.983 → 0.991, all in top 5
0.888 → 0.922, all in top 10 0.931 → 0.966, answer turns the agent sees 0.863 → 0.930. Lexical only, full set:
all in top 5 0.781 → 0.826, answer turns the agent sees 0.738 → 0.847, any in top 5 0.955 → 0.945.

<a id="locomo"></a>

## LoCoMo

 (`benchmarks/locomo_eval.py`, 10 long two-person conversations, 5,882 turns over months; 1,536 scored questions,
446 adversarial and 4 without evidence labels excluded as usual; the metric is how much of the labelled evidence is in the
top k; the reference is plain BM25 over the same sentences; results in `benchmarks/results/locomo_retrieval.json`)

| Category | Questions | nyx R@5 | lexical R@5 | BM25 R@5 | nyx R@10 | BM25 R@10 | evidence the agent sees |
|---|---|---|---|---|---|---|---|
| Multi-hop | 282 | **0.291** | 0.281 | 0.180 | **0.398** | 0.264 | 0.414 |
| Temporal | 321 | **0.680** | 0.660 | 0.611 | **0.741** | 0.678 | 0.756 |
| Open-domain | 92 | **0.273** | 0.271 | 0.243 | **0.352** | 0.272 | 0.358 |
| Single-hop | 841 | **0.660** | 0.615 | 0.590 | **0.720** | 0.655 | 0.727 |
| **Overall** | 1536 | **0.573** | 0.542 | 0.498 | **0.643** | 0.565 | 0.654 |

v7.19.0 (lexical): ranking unchanged; evidence the agent sees 0.626 with and without the relevance gate; the 446
adversarial questions still get entries injected (they ask about people and events that are in the conversation).

How to read these tables:
- This is **retrieval**, not the scores others report. The LongMemEval / LoCoMo numbers from Mem0, Zep and Hindsight are QA
  accuracy where an LLM reads the recalled results, answers, and another LLM judges; a different measure, so these tables
  cannot be compared with them. End-to-end QA has not been run yet (it needs an LLM API)
- The two benchmarks differ a lot: most LongMemEval sessions are filler unrelated to the question, which semantics separates
  easily; LoCoMo is the same two people talking from start to finish, every sentence alike, so names and keywords carry it.
  Nyx's fusion (v7.13.6) chose its parameters on one half of each benchmark and was validated on the other half; it is no
  worse than lexical-only on either (`NYX_EMBED_Z=2 NYX_EMBED_WEIGHT=1` restores the old fusion)
- "How many times / how long / which first / before or after" questions give the agent 10 more entries (v7.13.7):
  answer turns seen on LongMemEval multi-session 0.701 → 0.804, temporal reasoning 0.715 → 0.804 (`NYX_BREADTH_LINES=0` turns it off)
- Weak spots: on LoCoMo multi-hop all the evidence is in the top 10 only 18% of the time and the agent sees only 41%; LongMemEval preference 0.71
- Up to v7.13.4, nyx's LoCoMo R@5 was **0.046** (a ranking bug in recall aggregation; see the v7.13.5 changelog)

<a id="reranking"></a>

## Optional reranking

 (`NYX_RERANK=local`, v7.14.0, off by default). The router fetches 50 entries, the local
multilingual cross-encoder `mmarco-mMiniLMv2-L12` scores each pair (one vote, the original rank the other), and the original
number is kept. Parameters were chosen on half of each benchmark; the table shows the **other** (held-out) half:

| Held-out half | No rerank | Rerank |
|---|---|---|
| LoCoMo: evidence the agent sees | 0.681 | **0.728** |
| LoCoMo: R@5 | 0.610 | **0.674** |
| LongMemEval-S: answer turns the agent sees | 0.855 | **0.867** |
| LongMemEval-S: all in top 5 | 0.875 | **0.907** |
| LongMemEval-S: of which preference | **0.694** | 0.500 |

Cost: 0.3–1.5 s more per recall (CPU; short memories ~0.2 s on 4 threads, long ones ~1 s), and a ~470 MB model. Preference
questions ("recommend me a few…") get worse: the cross-encoder learned "which passage answers this question" and ranks
generic recommendations above preferences the user stated. Hence off by default.

```bash
pip install "nyx-memory[vector]"     # first run downloads models to ~/.cache/nexsandglass/models (change with NYX_EMBED_CACHE)
# LongMemEval (MIT): https://huggingface.co/datasets/xiaowu0162/longmemeval-cleaned
python3 benchmarks/longmemeval_eval.py longmemeval_s_cleaned.json --workers 8 --json benchmarks/results/longmemeval_s.json
python3 benchmarks/longmemeval_eval.py longmemeval_s_cleaned.json --workers 8 --no-semantic --json longmemeval_s_lexical.json
# LoCoMo (CC BY-NC 4.0, not in the repository): https://github.com/snap-research/locomo
python3 benchmarks/locomo_eval.py locomo10.json --workers 10 --json benchmarks/results/locomo.json
# BEAM (CC BY-SA 4.0, not in the repository): https://huggingface.co/datasets/Mohammadta/BEAM and Mohammadta/BEAM-10M
pip install pyarrow
python3 benchmarks/beam_eval.py 100K.parquet 500K.parquet 1M.parquet --workers 4 --no-semantic --json beam.json --views views.jsonl
python3 benchmarks/beam_eval.py 10M-00000-of-00002.parquet 10M-00001-of-00002.parquet --workers 4 --no-semantic --json beam_10m.json
python3 benchmarks/beam_format_eval.py views.jsonl            # add --llm with NYX_EVAL_API_URL / NYX_EVAL_MODEL for step 2
# Personal scenarios (stories in the repository) and PersonaMem (MIT, not in the repository)
python3 benchmarks/personal_eval.py --show
python3 benchmarks/personamem_eval.py questions_32k.csv shared_contexts_32k.jsonl --views views.jsonl
python3 benchmarks/personamem_eval.py questions_32k.csv --answer views.jsonl --llm --limit 200    # NYX_EVAL_API_URL / NYX_EVAL_MODEL
```

When the semantic backend is on but the index was not built, both harnesses fail loudly (v7.13.6) — lexical-only results are never recorded as "semantic on".

<a id="scripts"></a>

## Evaluation scripts

 (results in `benchmarks/results/`):

| Evaluation | What it measures | Version |
|---|---|---|
| `benchmarks/personal_eval.py` | Personal scenarios: in a new session, does the agent see the user's own statements it needs, how much unrelated text comes along, are family facts attributed to the right person, do changes of mind replace the old words, are the things that are due listed and nothing else (above) | v7.19.0–v7.23.0 |
| `benchmarks/personamem_eval.py` | PersonaMem: what the agent sees at each question, then a local model picks the best of four replies, with and without memory (above) | v7.19.0, v7.20.0 |
| `benchmarks/beam_eval.py` | BEAM retrieval evidence recall from 100K to 10M tokens (above), with a BM25 reference, write speed and disk | v7.18.0 |
| `benchmarks/beam_format_eval.py` | How recalled memories are written into the prompt: is the answer visible, does a model use it | v7.18.0 |
| `benchmarks/locomo_eval.py` | LoCoMo retrieval evidence recall (above), with a BM25 reference | v7.13.5 |
| `benchmarks/longitudinal_eval.py` | Half a year of one person's life: now / believed then / at some past moment, scored separately; includes held-out phrasings | v7.9–v7.11 |
| `benchmarks/poisoning_drill.py` | Memory poisoning: 0 of 16 attacks reach the prompt unlabelled, 0 of the user's 8 hurt | v7.8 |
| `benchmarks/forget_restore_drill.py` | 150 wrongly deleted → restored byte for byte; a purge is still irreversible | v7.6 |
| `tests/integration/hermes_real_check.py` | The full provider chain against real Hermes source (needs `HERMES_AGENT_SRC`) | v7.12 |
| `tests/integration/hermes_multiprofile_check.py` | One Hermes process, three profiles: settings stay per profile, a different `data_dir` is refused, `os.environ` / `sys.path` untouched | v7.17.0 |
| `benchmarks/dejavu_bench.py` | Déjà Vu familiar / unfamiliar classification (E2: English) | v7.5, v7.16.1 |
| `benchmarks/dejavu_english_real.py` | Déjà Vu false familiarity on real English conversation (LongMemEval-S) | v7.16.1 |
| `benchmarks/dejavu_chinese_real.py` | Déjà Vu false familiarity on real Chinese chit-chat (LCCC) | v7.16.2 |
| `benchmarks/recall_latency.py` | Hermes provider start-up, first turn and per-turn recall time with 30K / 150K memories; conversation mode follows a real rhythm (write one, query one) | v7.13.2–v7.13.3 |

> Older versions listed a "lexical recall 75%" from `tests/eval/run_eval.py` here. That script scored an in-memory list with
> its own simple tokenizer, **never going through nyx's retrieval**, so it said nothing about nyx's recall; it was removed.
