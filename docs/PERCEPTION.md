# Predictive context with exact evidence preservation

## The implemented advantage and its boundary

The product can reduce the repetitive event detail sent to a costly local model
while continuing to ingest, store, verify and analyze every acquired raw event.
It also exposes a chronological forecast: what semantic and relational frame was
expected next, whether that expectation matched the actual observation, and which
events required retention because they were new or unexpected.

That forecast is a cheap deterministic predictor. It does not claim that a weaker
language model has inferred the hidden reasoning of a stronger one. The separate
[structural observability argument](STRUCTURAL_ADVANTAGE.md) explains how an
authenticated observation channel can expose a distinction absent from ordinary
logs, under explicit coverage and trust assumptions. Equally complete conventional
tracing has the same relevant information. Context compression is an implementation
cost comparison, separate from that information-channel claim.

There is no global false-negative bound, universal AI-detection guarantee, or
guarantee about activity outside the instrumentation boundary. Publication requires
the complete preregistered structural and real-model release gates. Software tests,
byte savings and a valid reconstruction certificate alone do not satisfy them.

## Public interfaces

```python
case = run_analysis(
    store,
    client,
    filters={"actor_id": "actor-p17"},
    limit=20,
    observation_budget=500,
    max_rounds=0,
    perception_mode="predictive_context",
    snapshot_last_seq=frozen_sequence,
    initial_after_seq=0,
    trusted_producers=trusted_producers,
)
```

The default mode is `predictive_context`. The baseline is
`full_model_context`. Both use the same source rows, provenance verifier,
deterministic analyzer, model-facing fields, base prompts, catalog and context
budget. The baseline sends every row's detail. The predictive mode may replace a
certified repeated row's detail with a compact occurrence entry referencing a
retained representative. It receives no additional scoring truth or privileged
answer.

`snapshot_last_seq` is optional for ordinary use. When supplied, it must be between
zero and the current checkpoint's `last_seq`. It fixes the source ceiling for
sequential comparisons even when saving the first case appends an internal
publication receipt. Paired cost runs use `max_rounds=0` to prevent different model
observation selections from changing the source data. Real additional-observation
acceptance is exercised separately.

Component inventory is selected at the same sequence ceiling. The case scope binds
the selected import ID, inventory hash and authenticated internal receipt; a later
import cannot silently enter an earlier analysis or the second arm of a frozen
comparison. Producer configuration is copied at analysis entry and must also remain
identical across a paired run.

The initial cursor is separate from historical observation scope. Earlier matching
rows can still be acquired by the read-only catalog. Internal bookkeeping receipts
remain in the authenticated store but are excluded from workflow/model evidence and
reported in row-budget accounting.

The selector API is:

```python
result = select_perception(
    events,
    relation_analysis,
    mode="predictive_context",
    trusted_producers=trusted_producers,
    protected_ids=newly_acquired_ids,
    snapshot_last_seq=frozen_sequence,
    max_context_chars=48_000,
)
# result: {"context": dict or None, "receipt": dict, "eligible": bool}
```

`encode_frames(events, trusted_producers)` returns an internal archive, prediction
records and rows sorted by ingestion sequence. `decode_frames(archive)` reconstructs
those rows exactly. The archive contains raw data and remains in memory; the saved
case holds store-backed references and commitments instead of duplicating all raw
logs and attestation bytes.

## A forecast made before seeing the current frame

Events are processed in ascending authenticated store sequence. This is ingestion
order; event timestamps remain logged observations and may disagree with that order.
Each actor/session/trace tuple has its own forecast history. Missing correlation
context forces full retention.

The predictor uses the previous two frame indices. It predicts the unique most
frequent successor only after at least two matching successor observations in the
past. A tied or insufficiently supported history causes an abstention. The current
event is then parsed and checked, its outcome is recorded, and only afterwards is
the successor table updated.

A future event cannot change a previous prediction. Full-snapshot findings and
frame boundaries may add retention requirements afterwards; they cannot change
the recorded past-only forecast or authorize an otherwise uncertified omission.
The property tests compare complete prediction prefixes with independently encoded
prefixes and with sequences whose future was replaced by hostile content.

## What makes a frame equal

The exact guard compares canonical frame **bytes**, not a model's similarity score
or a hash match alone. A frame includes all substantive event fields, complete
attributes, source and origin information, a provenance profile, and a relational
descriptor. Different event content cannot be hidden behind a similar short preview.

| Field class | Treatment |
| --- | --- |
| Actor, session, trace, component, parent, event type, action, outcome, duration and source | Exact frame equality is required. |
| Attributes, including nested messages, markers, component versions and target-component fields | Compared in full; a changed suffix or nested value creates a different frame. |
| Event ID, ingestion sequence and observed timestamp | Preserved for every occurrence in the visible event ledger. |
| Timing relations | Exact integer microsecond gaps to the previous same-lane event and to a known parent are included in the frame. Negative/ambiguous ordering forces retention. |
| Relational context | Previous semantic-frame commitment, parent visibility in the past, parent semantic commitment and recent component-role shape are included. |
| Valid producer attestation | Every raw row is independently verified. The frame binds verification outcome, producer, actor kind, configured component and an internal trust-configuration identity. |
| Per-event HMAC bytes | Kept in the raw store-backed residual; they can vary when ID/time vary even when the verified substantive frame repeats. |
| Invalid/unknown attestation | Full retention is mandatory. A repeated invalid signature does not become trusted through repetition. |
| Chain hash, received timestamp and other per-occurrence storage residuals | Preserved by exact reconstruction and bound by raw-record hashes; they are not discarded from the store. |

Marker/identity disagreements, changed relationships, changed substantive
attributes, new components and changed authority profiles therefore require full
retention or a context-budget fallback. An existing frame arriving in an unexpected
forecast context also remains full, even if ordinary deduplication could represent
it by reference.

Predictability does not make an observation true. A poisoned log remains untrusted
data. Model-suggested tool execution and attribution changes remain subject to the
same analyst validation as in full-context mode.

## Retention and the repeated-event ledger

Every deterministic finding citation remains represented in the model-visible
event set. All security-relevant contributors and nonroutine citations retain full
detail, independently of shortened display citation lists. Routine verified-producer
and repeated-motif citations may use the exact occurrence ledger, with the first
and last cited occurrences and each frame's representatives kept in full. This
rule does not depend on whether a display citation list happens to contain 24, 40
or more event IDs. Newly acquired observations, referenced parents,
the first/last occurrence of a frame, novel or unexpected frames, invalid provenance,
missing correlation context and temporal discrepancies are also retained.

Both modes use `event_table_v1`: `event_columns` names each position in `event_rows`,
and `provenance_columns` names each position in `provenance_profiles`. Each row has
a profile index instead of repeating the same profile keys. Attributes remain
complete objects. Finding `evidence_seq` lists refer to the unique `_seq` column;
the answer must still cite actual `event_id` values. This common exact encoding
reduces JSON/schema overhead equally for both arms.

`occurrence_columns` is `["event_id", "_seq", "occurred_at"]`. For a certified repeat,
the context contains a group such as:

```json
{
  "representative_event_id": "p-0003",
  "count": 2,
  "occurrences": [
    ["p-0045", 45, "2026-01-01T00:00:44Z"],
    ["p-0046", 46, "2026-01-01T00:00:45Z"]
  ]
}
```

The occurrence inherits the representative's repeated fields and verified
provenance profile, while retaining its own identity, time and sequence.
Each occurrence still names an actual acquired event. The model may cite a valid
ledger occurrence, because its represented fields and identity are visible; it may
not invent a new ID or cite a record outside the acquired context.

No novel attribute is silently shortened to fit. If required model context cannot
fit the same fixed character budget used by the full baseline, the model call is
not made and the final case records deterministic fallback. Every acquired raw row
still participates in deterministic checks.

`model_context_events(context)` decodes the complete model-facing projection, and
`context_evidence_ids(context)` returns its actual event IDs. The selector checks
`model_projection_reconstruction_equal` before allowing a call. This is separate
from raw-event restoration: individual signatures and storage residuals remain in
the authenticated store. The common prompt omits duplicate standard caveat
paragraphs and repeated random IDs in findings; the underlying facts and their
sequence-to-event mapping remain available in both modes.

## Exact certification scope

Let `E` be the complete acquired, sequence-ordered rows. The internal encoder creates
frames and per-occurrence residuals, and the implementation checks exact byte
equality after decoding:

\[
D(C(E), R) = E.
\]

Here `R` includes immutable store-backed residuals such as individual attestation
bytes and storage metadata. The transmitted model prompt alone is **not standalone
lossless storage**. The receipt explicitly sets
`decoder_requires_store_backed_residuals=true` and
`standalone_model_context_lossless=false`.

Under source integrity, configuration and decoder assumptions, exact restoration
preserves the declared deterministic query family: identity/time/sequence filters,
configured producer verification for every event, and the complete deterministic
findings/features/attribution/evidence result. The case uses the analyzer's result
over the full raw source, and a separate authority commitment binds that result.

Hashes identify and bind bytes; hashes alone do not authenticate a dishonest source
or replace protected checkpoints and chain verification. The residuals' trust is
conditional on the store/chain/attestation assumptions documented by the product.
Valid HMACs likewise depend on key custody and truthful producer instrumentation.

The certificate does not establish that arbitrary model text, reasoning or decisions
are identical after the representation changes. It always sets
`model_text_equivalence_certified=false`. Accepted model output still needs valid
citations and immutable provenance checks, and comparative decision quality remains
an empirical release gate.

## Honest conventional baselines and failure cases

The receipt also serializes two counterfactual representations over the same source,
frames, protection rules and provenance guard:

- **Exact-frame deduplication** uses a representative whenever the exact frame has
  already occurred and no mandatory retention rule applies.
- **Run-length coding** replaces only eligible consecutive repeats of the same frame.

These are context-byte comparisons. They do not call a model or claim measured
answer quality. Exact-frame deduplication can match or outperform the stricter
predictor-gated selector. When it does, the product reports that result; it cannot
claim prediction creates more information or better compression than an equivalent
lossless baseline.

Sources with unique attributes, changing counters, fresh unknown provenance,
unpredictable timing, or many protected anomalies may provide little or no omission
benefit. Microsecond timing variation is preserved rather than rounded away for a
better result. A no-redundancy control returns the full context with
`fallback_reasons=["no_certified_repetition"]`. If the repetitive representation is
not smaller, it returns the full context with `compression_not_smaller`. These are
explicit representation fallbacks; a valid full-context model assessment can still
be accepted.

## Receipts and paired measurements

Each case stores `perception.receipts`. The final entry is selected by
`perception.final_receipt_index`. Each actual model receipt links back through
`perception_receipt_index`; a selector preview without an actual call has
`model_call_attempted=false`.

| Receipt field | Meaning |
| --- | --- |
| `original_event_count`, `shown_event_count`, `omitted_event_count` | Original acquired rows, full-detail rows shown, and rows represented by the ledger; original equals shown plus omitted. |
| `source_events_sha256`, `source_membership_sha256` | Commitments to exact source rows and ordered identity/sequence membership. |
| `shown_membership_sha256`, `omitted_membership_sha256` | Commitments to the two disjoint representation memberships. |
| `reconstruction_sha256`, `input_reconstruction_equal` | Exact raw-event restoration check. |
| `model_projection_reconstruction_equal` | Exact restoration of all model-facing fields from the actual column/ledger representation. |
| `model_context_format`, `context_sha256` | Wire-format version and commitment to the actual serialized evidence context. |
| `authority_sha256` | Commitment to the deterministic result used by the case. |
| `protected_evidence_ids`, `all_protected_retained` | Mandatory protected rows and the retention check. |
| `full_detail_citation_evidence_ids`, `security_protected_evidence_ids` | Citation landmarks and all nonroutine contributors requiring full detail. |
| `finding_citation_evidence_ids`, `all_finding_citations_represented` | All finding citations, each represented by full detail or an exact routine occurrence ledger. |
| `novel_evidence_ids`, `unexpected_evidence_ids`, `new_evidence_ids` | New frames, forecast misses, and newly acquired observations. |
| `decisions`, `retention_reason_counts` | Per-event reasons and aggregate retention counts. |
| `omission_references` | Event ID, sequence, representative ID and raw-record hash for every omitted detail row. |
| `context_bytes`, `full_context_bytes` | Actual canonical serialized context sizes, excluding shared system prompts. |
| `exact_frame_baseline_context_bytes`, `run_length_baseline_context_bytes` | Counterfactual conventional context sizes. |
| `predictor`, `guard_wall_ms` | Past-only prediction counts/support rules and actual selector elapsed time. |
| `fallback`, `fallback_reasons`, `status` | Explicit no-benefit, invalid-metadata or context-budget outcomes. |

For a real cost comparison, freeze source rows, snapshot, component inventory, trust
configuration, model settings and the release protocol before holdout calls. Both
arms must produce accepted, non-degraded cited cases over the same source and
authority commitments. Compare actual server-reported `prompt_tokens` across all
attempted calls. Context bytes, guessed token counts and fake completions cannot
replace real usage receipts. Score the predeclared decisions independently of the
representation, and retain failures and counterexamples.

Decision quality uses strict `tracking_decisions` tuples whose values and cited
membership are independently revalidated against raw evidence. Every submitted
tuple must be correct; an extra wrong or contradictory tuple invalidates the set.
Free-text explanations remain unscored for this gate, and a response without
structured decisions cannot pass it. Correct tuples on unrelated filler events do
not satisfy a preregistered requirement to track the observed producer's actions.

## Focused verification

```sh
python -m unittest discover -s tests -p test_perception.py -v
python -m unittest discover -s tests -p test_analyst.py -v
```

The tests cover lossless reconstruction and declared-filter equivalence across
varied sequences; prefix invariance of predictions; exact attribute, relation,
marker and timing novelty; poisoned messages; fresh valid HMACs versus tampering
and unknown producers; unchanged authority across frozen input modes; mandatory
retention; explicit no-redundancy fallback; and equality of baseline/fallback model
inputs. These are implementation checks, separate from real-model holdout results.
