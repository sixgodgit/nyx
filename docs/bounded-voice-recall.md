**Bounded voice recall**

Nyx 7.27.0 adds this optional, read-only capability for a voice client. Scoped
GPT-Live follow-ups are supported by Conduit iOS 2.7.0 build 299 or newer and
notifier 0.243.0 or newer. Model use and timing require live-call validation.

```python
block = provider.voice_recall_block(
    "Am I allergic to peanuts?",
    session_id="current-call",
    max_utf8_bytes=500,
    timeout_seconds=0.75,
)
```

The provider must already be initialized for the authorized Hermes profile.
`session_id` is trace metadata, not permission to select another store. The host
must enforce memory-sharing consent and its current call/turn/revision before
requesting or sending this block.

| Parameter | Contract |
| --- | --- |
| `query` | Text; whitespace is normalized, with at most 500 normalized Python characters. Raw inputs over 2,000 characters are rejected before normalization. |
| `max_utf8_bytes` | Integer 0–4,000, default 500; booleans are rejected. Zero returns no facts. |
| `timeout_seconds` | Finite number 0–3, default 0.75; booleans are rejected. Zero returns no facts. |
| Return | Complete text within the UTF-8 byte limit, or an empty string. No partial evidence prefix. |

The byte limit covers the entire Nyx block: headings, dates, source labels,
separators and any presentation guidance. It is a secondary admission limit;
token estimates retain their existing units. Recall also uses the remaining
shared provider context allowance after the larger of the system/voice context
reservations. Missing required context prevents ordinary recall from replacing
it. A client that adds its own reference wrapper must reserve those bytes
separately before choosing the Nyx limit.

**Optional adjacent-turn recall**

A scoped client sends `voice_turn` with lowercase UUIDv4 strings for
`call_id` and `turn_id`, a positive increasing `revision`, and the session
ID `conduit-voice:<call_id>`. A short supported follow-up can name the
preceding queued result via `previous_revision`. Nyx checks the same call,
a different utterance, the exact revision and a single trusted canonical
source. If the budget dropped another eligible record, the sole remaining
source cannot become a follow-up focus. Queue receipts remain independent.
Nyx rereads the source and fits the entire evidence to the current
budget. The in-memory cursor retains its source ID for 120 seconds, with a
maximum of 32 calls per provider. The client rotates the call ID on reconnect
or consent changes. Requests without these fields retain stateless recall.

**Location questions**

For supported Chinese and English questions about a specific object in a
container, Nyx checks the object as well as the shared location word before
packing lexical hits. Semantic candidates retain their existing gate.
For current-location questions a strictly later, trusted, explicitly marked
correction can displace an earlier direct statement about the same named
item from the same origin. Both must be eligible candidates. A correction
that cannot fit does not cause the displaced record to reappear.
For example, “Correction: My red scarf is now on the chair.” can replace
“My red scarf is in the cupboard.” for “Where is my red scarf?”.

This is a limited rendering rule. It leaves the journal, general search
and historical queries intact. Different wording, tied times, missing
candidates and transcription errors can still lead to old or missing results.
See the [local comparison](voice-check.md).

**Evidence and isolation**

The voice path admits a full original canonical record as one indivisible unit.
A shorter derived summary cannot hide a trailing condition or negation to fit
the budget. For example, the following record is included whole or omitted:

```text
我对花生过敏，
但是花生油还没有确认。
```

Each admitted item rebinds its evidence to the current canonical source ID,
line, origin and trust signal. Derived structured fields, relations and temporal
windows do not become properties of the original quote. Anonymous, missing,
forgotten or tainted sources are omitted. External sources retain their
unverified source label; rendering does not upgrade their authority. Original
text, canonical IDs and journal bytes are not rewritten. Ordinary host recall
keeps its existing derived-fact contract.

The provider's captured `StoreContext` and settings own the read, regardless of
the caller's ambient store. A monotonic deadline begins before the provider
lock wait. Reinitialization or shutdown invalidates a queued or in-flight voice
read, and an obsolete initializer cannot reopen voice under a different store.

**Deadline and trace limits**

This path skips the normal prefetch warm-thread join. Lock acquisition and the
planner use the request deadline, and late results are discarded. Python cannot
cancel arbitrary synchronous provider or database I/O: a host must bound its
own wait as well. A small limit can therefore produce an empty result without
claiming that no matching memory exists.

`context_trace("conduit_voice_recall")` records generated evidence IDs, output
hash and token accounting without memory text. `sent` and `applied` remain
unknown. A lock rejection or invalidated queued call may return before creating
a new trace, so the host must not treat a prior trace as acknowledgement of the
current request. Sending, server acceptance and model utilization require
separate client observations.

The shared `render_host_context()` and `recall_host_context()` helpers also
accept an optional nonnegative `max_utf8_bytes`. Their default is `None`, which
preserves prior export and rendering behavior. The voice-only canonical policy
is internal and is not the default for other host adapters.

**Conduit integration and validation**

The companion notifier route supports an optional bounded request:

```json
{"query":"Am I allergic to peanuts?","max_utf8_bytes":450,"timeout_ms":750}
```

The HTTP contract accepts 1–4,000 bytes and 100–1,000 milliseconds. These are
route limits, distinct from the direct provider's limits above. With a compatible
Nyx provider it calls `voice_recall_block`; an older provider falls back to
`prefetch()` with a bounded waiter and whole-result admission. Oversized legacy
results are omitted instead of sliced. A request containing only `query` keeps
the previous route behavior. Dashboard authentication remains the host's
responsibility.

Run the optional real integration against explicit source checkouts:

```bash
HERMES_AGENT_SRC=/path/to/hermes-agent \
CONDUIT_NOTIFIER_SRC=/path/to/hermes-conduit-notifier \
CONDUIT_EXPECT_CONTEXT_FALLBACK=1 \
python -m pytest tests/test_voice_recall_budget.py tests/test_voice_recall_real.py -q
```

The real test uses disposable Hermes homes and Nyx stores, actual Hermes
provider discovery, actual notifier HTTP handlers and the source Nyx provider.
Only host configuration/file-read inputs are fixtures. It checks full
multiline conditions, byte admission, canonical trace, external and tainted
sources, ambient profile isolation, short lock deadlines and recovery,
unchanged legacy requests, and forget/restore without journal or ID rewrites.
The test is skipped when source checkouts are absent or the notifier predates
the optional route. It does not test dashboard login, network transport, real
audio, ASR accuracy, iOS/CarPlay/Watch hardware or model utilization.

Validated source baselines: Hermes
`1047b6411692fccadc49dece77a1f24a87639f87`; companion notifier
`e475743a5d9361ae844726d7329153b4779d8780`. Verification totals and branch
publication status are recorded separately in [PLAN.md](../PLAN.md).
