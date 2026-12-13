# Local analyst and observation loop

The analyst combines deterministic relation analysis with optional interpretation
by an operator-controlled local language model. Its purpose is to explain evidence
and identify useful additional observations inside the existing log store. It is
not a universal AI detector, an autonomous investigator of external systems, or a
source of verified actor identity.

## Runtime interfaces

```python
from ai_observatory.llm import LocalModelClient
from ai_observatory.analyst import run_analysis

client = LocalModelClient(
    "http://127.0.0.1:18772/v1",
    model=None,             # The server may select its loaded model.
    timeout=30,
    max_tokens=512,
)

case = run_analysis(
    store,
    client,
    filters={"actor_id": "worker-a"},
    limit=20,
    trusted_producers=operator_trust_configuration,
    max_rounds=2,
    observation_budget=500,
    perception_mode="predictive_context",
    initial_after_seq=0,
)
```

The `store` is an already configured `Store`. Trust configuration stays inside the
application and is never placed in the model prompt. Passing `client=None` produces
and persists a deterministic case with `model_used=false` and
`degraded_reasons=["model_not_configured"]`.

`LocalModelClient.complete(messages, purpose=..., temperature=0)` returns a `text`
and `receipt` dictionary. Transport/server failures return an empty text and a
failure receipt; invalid constructor/request arguments raise `ValueError` before a
request is attempted. The analyst catches client exceptions and saves a degraded
case. The runtime's exact `local_model_hourly_budget_exhausted` exception is retained
as a specific budget failure, without copying arbitrary exception text.

## What actually happens

1. Capture `Store.checkpoint()["last_seq"]`. Every acquired event must be at or below
   this immutable sequence boundary. Events appended while the model is working
   cannot silently enter the case.
2. Read the initial bounded rows under the operator's filters, preserving ascending
   store sequence order. Run deterministic relation analysis and independently
   verify configured producer attestations.
3. Give the local model a bounded representation of the evidence, relation
   findings, verified AI evidence IDs, remaining budget, and observation catalog.
4. Validate each model-proposed observation. Execute accepted selections only by
   calling the fixed, parameterized `Store.query` interface. Return new observations
   and refusal reasons to the model. At most two observation rounds are possible.
5. Request a final cited interpretation, validate its JSON, citations and
   attribution, and persist the entire case with `Store.save_case`.

`initial_after_seq` selects the starting cursor of the initial page. It does not
forbid historical observations: allowed catalog queries may still obtain earlier
events under the original filters and frozen ceiling. Database-owned internal
case/SBOM bookkeeping receipts are excluded from workflow evidence and explicitly
counted against row budgets. Incoming source labels cannot mark an external event
as internal; that origin is assigned by the store.

The final model prompt preserves newly acquired events and all deterministic
finding citations, with security-relevant detail retained in full. The
[predictive context selector](PERCEPTION.md) may replace certified
repetitive detail with an exact occurrence ledger, while every raw acquired row
continues to receive deterministic/provenance checks. Model context is bounded to
48,000 characters; required novel content is not silently clipped. A context that
cannot fit produces explicit deterministic fallback. Receipts record the exact
event IDs supplied in each call. A final citation must name a full row or a valid
represented occurrence in the final model context.

Both modes use the same exact column table and provenance-profile dictionary to
avoid repeating field names. Every substantive model-facing event value is kept;
the selector verifies that decoding either representation restores that same
projection. Standard trust caveats appear once in the shared system message, while
the full deterministic authority remains in the case. A character bound does not
guarantee that a server's token context will fit. Deployment acceptance checks the
rendered chat template with the actual tokenizer; a server capacity rejection is
recorded as a degraded failure, without truncating the evidence or resizing the model.

## Read-only observation catalog

Every request must name an event already acquired. The selected catalog entry takes
its required exact filter from that anchor event.

| Catalog entry | Required filter obtained from the anchor | Intended observation |
| --- | --- | --- |
| `trace_context` | `trace_id` | Continue or inspect an observed trace. |
| `session_context` | `session_id` | Inspect an observed session. |
| `actor_history` | `actor_id` | Inspect further activity by an observed actor. |
| `component_activity` | `component_id` | Inspect further activity involving an observed component. |

Example model proposal:

```json
{
  "additional_observations": [
    {
      "catalog": "trace_context",
      "anchor_event_id": "event-2",
      "direction": "after",
      "limit": 25,
      "filters": {},
      "reason": "Check later outcomes within the same trace."
    }
  ]
}
```

Only `catalog` and `anchor_event_id` are required. The default direction is `after`
and the default limit is 25. `after` starts beyond the latest currently observed
matching event, which allows a proposal to obtain genuinely new rows instead of
repeating the initial query. `before` reads a bounded ascending set of earlier
matching rows; it does not promise the nearest preceding rows when the bounded
query cannot reach them. A selection with no new evidence records that limitation.

Optional filters are limited to `actor_id`, `session_id`, `trace_id`, `event_type`,
`component_id`, `since`, and `until`. Operator filters always remain in effect.
Exact filter values must already occur in acquired evidence, and time filters
require a timezone and may only narrow the operator's time window. Unknown fields,
unknown anchors, unobserved values, broader scope, and unlisted catalog entries are
refused. These are local store selectors; they never initiate contact with an actor
or component.

The model has no shell, SQL, file, URL, network, configuration, or arbitrary function
tool. Those fields and tool requests are rejected. Observation selection does not
authorize any change to an observed system.

## Budgets and strict input handling

| Boundary | Maximum or behavior |
| --- | --- |
| Observation rounds | 2; callers may select 0, 1, or 2. |
| Selections per round | 3. An oversized proposal is rejected. |
| Rows per selection | 100. The effective limit is reduced to the remaining row budget. |
| Total acquisition budget | 500 returned rows, including initial rows, duplicates, and rows excluded by the snapshot boundary. |
| Initial rows | `min(limit, observation_budget)`; `limit` is validated between 1 and 5,000. |
| Model calls | At most two observation calls and one assessment call, subject to runtime call budgets. |
| HTTP request body | 512 KiB. |
| HTTP response body | 1 MiB plus one byte used to detect overflow. |
| Model text | 32,768 characters. |
| Call deadline | Configured positive timeout, at most 120 seconds; the deadline also interrupts a slow header/body stream. |
| Output JSON | Bounded depth, node count, integer magnitude and text; duplicate keys, non-finite numbers and invalid Unicode are rejected. |

A single complete Markdown JSON fence is accepted, including ` ```json ` output
from a local Bielik-compatible service. Trailing instructions, prose surrounding
the object, incomplete fences, additional top-level objects, and extra schema
fields are refused. A server response with `finish_reason="length"` is treated as
truncated and cannot become an accepted assessment.

The client accepts HTTP(S) literal loopback addresses and the `localhost` spelling,
which it maps directly to `127.0.0.1`. It does not follow redirects, resolve arbitrary
hostnames, read proxy environment variables, or send an API credential. URL
credentials, query strings and fragments are rejected.

## Assessment and provenance authority

An accepted interpretation has the following shape:

```json
{
  "summary": "The later event records a completed workflow stage.",
  "attribution": "insufficient_evidence",
  "findings": [
    {
      "code": "model_observation",
      "severity": "info",
      "explanation": "The acquired log records completion; it does not establish AI authorship.",
      "evidence_ids": ["event-4"]
    }
  ],
  "tracking_decisions": [
    {
      "event_id": "event-4",
      "actor_id": "worker-a",
      "component_id": "component-a",
      "trace_id": "trace-a",
      "provenance": "unknown",
      "verified": false
    }
  ],
  "limitations": ["Only the scoped log events were observed."]
}
```

The model must copy the deterministic attribution exactly. Every finding must cite
1–20 distinct model-visible event IDs. Unknown or omitted IDs, invented finding
codes, invalid severities and attempted attribution changes invalidate the entire
model assessment. A conservative English/Polish prose check also rejects explicit
unattested assertions of verified AI activity. This text check is an additional
guard, not a complete semantic verifier for arbitrary language.

`tracking_decisions` is validated independently by `tracking.validate_tracking`.
Each tuple must have exactly the six displayed fields, match its cited acquired
raw event, and match a fresh configured producer verification. A wrong field,
non-Boolean verification value, unknown/uncited event, extra field, repeated event
or contradictory tuple rejects the entire model assessment. No prose is parsed as
a scored tracking decision. Legacy responses without this field can retain a
bounded cited interpretation, but are explicitly `tracking_scored=false` with
`tracking_status="unscored_missing"` and cannot satisfy native decision-quality gates.

The authoritative case `attribution`, `summary` and `findings` always come from
deterministic analysis. `summary` follows the deterministic analyzer's structured
summary shape. Accepted model text is separate in `model_assessment` and is marked
`interpretation_only=true`; `assessment` points to that interpretation when valid,
or to an explicit deterministic fallback when invalid/unavailable. No untrusted
model prose changes `verified_ai_evidence_ids` or the provenance trust configuration.

`verified_ai_evidence_ids` is computed by `verify_event`: the event must have a valid
attestation from a configured producer whose `actor_kind` is `ai`, and its component
must match the configured component. A valid service/observer signature is not an
AI attestation. Claimed labels, a model name in a message, behavioral similarity,
routing markers, declared SBOM components and the analyst's opinion cannot replace
this requirement. The HMAC mechanism depends on shared-key custody and the
truthfulness of the instrumented producer; it does not independently measure the
running model or establish non-repudiation.

The system prompt treats every log string, component description and earlier model
output as untrusted evidence. Prompt instructions are not the enforcement boundary:
the fixed catalog, scope validation, row limits, citation checks and immutable
provenance fields remain enforced in application code.

## Case and receipt audit fields

`observation_rounds` retains each proposal, every accepted/refused selection, the
effective query, returned observation IDs, newly acquired evidence IDs, and
`before_evidence_ids`/`after_evidence_ids`. Invalid proposals retain bounded raw
output as untrusted data and a refusal reason. `model_rejections` does the same for
invalid final assessments. Such rejected text must never be treated as an accepted
finding by a consuming UI or API client.

`model_receipts` records actual request/response SHA-256 hashes, byte counts, status,
HTTP status, start/end timestamps, wall time, configured and server-reported model
name, and token usage when the server reports it. The receipt contains no prompt,
response body, trust key or API secret. Its `context_evidence_ids` are application
metadata showing what evidence the call received.

A complete response hash covers the received HTTP response body. An oversized or
interrupted response is explicitly marked `response_hash_scope="received_prefix"`;
its hash must not be interpreted as a complete server response hash. A connection
failure has no fabricated response hash or token usage. A client-side diagnostic
receipt is marked as such and does not invent network activity.

Model names and token counts are server-reported metadata. Hashes demonstrate which
bytes were sent/received by this client; they do not prove model weights, hardware,
honest inference, energy consumption, or a third party's identity.

`model_used=true` means a validated final model interpretation was accepted. A model
may have proposed useful observations before its final answer failed validation;
that case still uses deterministic fallback and sets `model_used=false`, while
retaining the actual proposals, receipts and newly acquired evidence. `degraded`,
`degraded_reasons` and `model_participation` make that distinction visible.

## Verification

Run the local fake-server tests without any external service:

```sh
python -m unittest discover -s tests -p test_analyst.py -v
```

The tests exercise the real HTTP client, SQLite store, event normalization,
attestation verifier and analyst loop. They cover actual new rows across two
rounds, consumption of those rows by the final prompt, persisted cases, exact byte
hash receipts, immutable sequence boundaries, duplicate-row accounting, row and
call bounds, rejected executable-looking requests, scope expansion attempts,
hostile log content, forged/incorrect provenance, unknown citations, strict JSON,
unavailable models, local endpoint restrictions and slow-response deadlines.

These tests establish behavior against controlled fake completions. A release must
separately report its real local-model acceptance run; fake-server tests do not
claim that a real model participated.
