# Conditional observability advantage and release protocol

## Version and qualification history

Implementation `0.1.1` uses protocol `aioc-conditional-observability-v2`. The complete, unchanged v1 qualification result is retained under `validation/evidence/history/v1`. It remains a failed product qualification (`NO_PUBLISH`), even though its exhaustive structural check passed all 864 declared states and the paired input-token counts were 17,076 for full context and 13,087 for predictive context, a reduction of approximately 23.36027%.

The v1 active assessment cited newly acquired events in its finding, but its scored tracking tuple selected an event already present before acquisition. The automation-pair findings used sequence numbers instead of raw event IDs. Those results motivate the response-handling revision; they are not rescored or replaced by it. The v1 corpus is retired as release validation and may inform development only. V2 keeps exactly the same 17 required gates, minimum three complete pairs, minimum 20% paired input-token reduction, tracking-quality requirements and scoring rubric.

A pre-freeze development regression on the retired v1 corpus then passed both AI assessments and active acquisition, but rejected four control assessments that confused behavioral attribution or declared labels with configured per-event provenance. The final interface revision explicitly distinguishes these fields, uses the complete static legal output domains, and prefers observable `agent.action` records over background service observations when no newly acquired event is available. It supplies no hidden expected identifiers, selected correct tuples or case-dependent answer domains. Both comparison arms use the same interface and include its actual prompt cost. Successful tracking demonstrates faithful use of supplied authenticated metadata; it does not demonstrate that the model independently inferred authorship without those observations. All development attempts remain separate from the new qualification.

A subsequent development regression passed five of seven analyses; both automation assessments still selected background records with an incorrect event-provenance label. The operational focus is therefore explicit in the final prompt: all newly acquired IDs if any, otherwise all acquired `agent.action` IDs, otherwise all acquired IDs. This policy includes verified, unverified and forged action records alike and never reads the evaluator's required IDs or truth labels. It limits the interpretation of a successful result to following this declared observation policy and correctly tracking the cited event; independent discovery of the most relevant event is not claimed. The additional focus list is included in both arms' measured input cost.

The next development regression correctly tracked automation but confused untrusted AI claims with configured provenance in both forged-claim assessments. The final adapter therefore adds `tracking_provenance_by_event_id` for every operational-focus ID, decoded exclusively from the existing public model-context projection. It repeats that event's already available `provenance` and `verified` values in a named object; it does not inspect hidden truth, supply new observations, filter by the correct answer or construct the complete tracking tuple. These two scored fields are explicitly provided system-verification results. Successful model output establishes their faithful use, not independent authorship inference. The adapter and its measured token cost apply equally to both arms, while the independent raw-event verifier and all release criteria remain unchanged.

The v2 structural holdout changes only the request horizon from three to four. It is a new complete-execution universe, disjoint from the retired v1 universe by request count. Their shorter prefixes and generator semantics remain shared; complete-state disjointness does not establish statistical independence, external replication or generalization. The v2 holdout was not executed when this revision was prepared. A later native qualification must generate a new private state, fresh run/session/event identities and newly executed observed-model actions before its paired comparisons.

## The claim this product can test

The structural claim concerns **information available through a specified observation channel**, not a universal advantage of one neural network over another. A computationally unlimited tracker cannot recover a hidden distinction from two executions that produce exactly the same input. A small deterministic verifier can recover that distinction if an authenticated observation channel exposes the relevant fact and the stated coverage and trust assumptions hold.

The executable certificate checks this claim over a finite execution model. Real analyst quality, actual model input-token cost and active observation use are separate empirical gates. Passing the certificate or the software tests alone does **not** permit publication under `PRODUCT_RELEASE_GATES.json`.

No empirical global capability ranking is asserted between the observed model and Bielik. The strong comparator in the information theorem is an ideal, unbounded observer restricted to the weaker channel. A separate claim that one real model is generally stronger would require independent task-relevant evidence; parameter counts do not establish it.

## Explicit channels and declared queries

Let `W` be the set of executions in the declared finite protocol, `O` an observation function, and `Q` the declared query family. The **fiber** of an observation is the set of executions producing that same observation.

| Channel | Information available | Intended role |
| --- | --- | --- |
| `O0`: restricted ordinary access log | Request identity, captured time, method, operation path, status and response byte count | A deliberately explicit incomplete channel. It is not a representation of all conventional logging. |
| `O1`: authenticated observations | The exact same `O0`, observer-authenticated marker/backend/trace statements, event ancestry, configured producer verification, declared component inventory and its authenticated metadata receipt, and evidence-chain/checkpoint verification | The product's bounded extra observations. |
| `O2`: complete conventional tracing | Complete trace/span identity, backend/component/version observations, configured producer verification, and equivalent authenticated append-only storage/inventory receipts | A strong baseline with the same relevant information. Query-equivalence with `O1` is expected. |

The finite query family is: request-to-backend mapping; recorded parent links; **declared** component versions; and configured producer verification status. It does not include undisclosed reasoning, subjective intent, hidden model internals, all actions outside instrumentation, or actual installed binary contents. A logged parent relation remains an instrumentation claim. A signed inventory remains a declaration.

### Conditional impossibility for `O0`

Suppose two executions `w` and `w'` satisfy `O0(w) = O0(w')` but `Q(w) != Q(w')`. Every deterministic tracker receiving only `O0` must return the same answer for both. It therefore cannot be correct on both. Randomization cannot provide certainty for both either: its output distribution is identical on identical input. Model capacity, longer prompts, chain-of-thought and a more capable observed agent do not restore an absent bit of observation.

This is a distribution-free statement about exact recovery for **every** execution in that fiber. The report also computes the optimal joint-query success rate for the explicitly balanced finite universe. That finite, uniform-distribution number is **not a real-world detection accuracy estimate** and must not be used as one.

### Conditional recovery for `O1`

If each `O1` fiber is contained in an `O0` fiber, and at least one `O0` fiber is split, `O1` properly refines `O0`. If `Q` is constant in every `O1` fiber, a decoder of `O1` can recover the declared queries exactly for that finite universe. The certifier checks both properties exhaustively and supplies a witness pair with identical ordinary-log bytes and different authenticated observations.

The extra capability comes from additional measured and authenticated context, not from Bielik inventing information. `O2` is given comparable information and verification facilities; the certificate checks that it recovers the same declared queries. There is no information-theoretic advantage over equally complete conventional tracing.

## Trust and coverage assumptions

All relevant in-scope actions must cross the owned instrumentation boundary. The observer must correctly record the backend and correlation context. Producer registrations must correctly bind producer kind, key and component. Shared signing keys must remain secret. The chain key and a retained checkpoint must remain protected. Required observations must be available in the acquired snapshot. Clocks and marker validity are interpreted at the captured event time, not as evidence of arbitrary causal truth.

The finite controls check semantic tampering, retained-checkpoint tail removal, SBOM-body substitution, unsigned marker claims inside an otherwise valid chain, missing coverage, marker time inconsistency, wrong producer/component bindings, and service/unsigned/forged-AI controls. They also demonstrate the limit: possession of a trusted AI signing key can create a valid attestation. That key-compromise case is outside the guarantee; it is not misrepresented as a protected negative control. Actions outside the observation boundary can remain indistinguishable.

A marker is a routing observation. It is neither authorization nor proof of AI. Only a valid configured `actor_kind=ai` producer attestation, bound to its registered component, establishes the product's scoped `verified_ai_activity`. This verifies configured producer provenance under shared-key trust; it does not independently measure the model's architecture or establish the truth of every logged statement.

## Finite model, exhaustive validator and truth isolation

Development and holdout are disjoint by request horizon and frozen factor sets:

| Split | Request horizon | Visible variants | Route assignments | Parent shapes | Producer states | Declared versions | Executions |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| Development | 2 | 2 | 4 | 2 | 3 | 2 | 96 |
| V2 holdout | 4 | 3 | 16 | 3 | 4 | 3 | 1,728 |

The v2 count is `3 × 2^4 × 3 × 4 × 3 = 1,728`. The development universe and its count of 96 are unchanged. The retired v1 holdout had horizon three and 864 executions; it is retained with the original negative product qualification and is not included in the v2 release holdout. The freeze manifest and validator read their registered horizons from the current protocol. The execution generator and structural PASS conditions are unchanged.

The execution generator emits normalized signed events through the actual `Store` and writes a component import with its internal metadata receipt. Request IDs and timestamps depend only on elapsed request index. They do not encode future route choices, scenario IDs, split labels or truth classes. The hidden scoring ledger is separate from the captured observations and is passed only to the validator after projection.

The validator does not call `Store.verify_chain` or the product's provenance verifier to decide the theorem's result. It independently recomputes exported chain HMACs, checkpoint authentication, inventory bindings and producer HMAC verification, then cross-checks its producer verdicts against the product. It checks allowed observation fields, exact fiber refinement, query recovery and prefixes shared by executions with different futures. Identical captured pasts must yield identical prefix projections. This is algorithmic implementation independence inside the repository, **not an external audit or formal proof-assistant verification**.

The generator is an executable finite operational model, not an actual deployed AI workload. The native acceptance harness must separately demonstrate real observed-model participation, real proxy activity, actual analyst calls, acquired observations and cited decisions. Synthetic fixtures, scripted completions and unit-test HTTP servers cannot satisfy those empirical gates.

## Exact preservation for declared deterministic authority

Let `E` be the complete acquired event sequence, `C(E)` its compressed representation, `R` any immutable authenticated residual needed to restore omitted detail, and `D` the decoder. If the certificate establishes

`D(C(E), R) = E`

with exact event order, all semantic fields and bound metadata restored, then every deterministic predicate `f` in the declared family satisfies

`f(D(C(E), R)) = f(E)`.

The release family covers normalized-event reconstruction; exact identity/time/sequence filters; the complete deterministic `analyze_relations` authority result, including findings, features, attribution and evidence IDs; and every event's configured producer verification. A separate authority digest binds the result actually used for the case. Full checks run over every acquired raw event before context selection.

The prediction decision must occur before learning the current event. Omission requires an exact certified repeat, not a model's opinion that a change is unimportant. Identity, sequence, time and correlation remain in the occurrence ledger. Changed attributes, components, relations, marker assertions, invalid or unknown attestations, anomalies and citation-critical records remain visible or force a full-context fallback. If valid per-event signature bytes are retained only in immutable store-backed residuals, the certificate must say so: the model-visible context alone is **not** standalone lossless storage.

This theorem does not prove that an arbitrary LLM produces identical prose or decisions from differently represented input. Those effects are tested by the paired empirical gate. It also does not establish that prediction beats ordinary exact-frame deduplication or run-length coding. Those conventional lossless representations are reported on the same corpus. If they match or outperform the predictive representation, the release must disclose that result and limit any measured cost claim to the raw-context comparator actually beaten.

The no-redundancy/novelty control must show zero unsupported omissions and explicit fallback where necessary. A compressor that selects away difficult evidence, drops failed verifications or changes the acquired source is not admissible.

## Metadata chain ownership and publication hashes

Database schema 2 records `origin` and `chain_version` in each chain entry's authenticated payload. Public `Store.append` always writes `origin=external`; an incoming `_origin`, source name, event type or receipt-shaped object cannot select internal origin. Only the private transaction path used by `import_sbom` and `save_case` can create an `internal_metadata` receipt.

An import or case is committed atomically with a receipt binding the SHA-256 of its full canonical object, excluding only the attached `chain_receipt` locator. The locator names the actual event, sequence and chain hash. Reads and `verify_chain` check the retained table body against that authenticated receipt, including when a plain table digest has been recomputed after a rewrite. A case receipt binds the proposed publication content; publishing it elsewhere remains a separate permission and release-gate decision.

Version 1 event chains remain verifiable as external records. Legacy SBOM/case objects with only plain digests are not silently promoted to authenticated history: they fail an explicit missing-receipt check. Reimporting creates a newly bound latest inventory, but does not authenticate old retained table rows; those rows still prevent a whole-store integrity PASS. For a fully verified store, initialize a new product state and reingest or reimport trusted source material, or use a future separately audited migration. A shared key holder can still recompute the chain; protected checkpoints and key custody remain necessary. Automatic analysis acknowledges only the last sequence of its completed input page. It skips internal-receipt-only pages without creating a case and preserves concurrent new workflow records for later pages; advancing to the post-analysis database tail would lose those records.

## Preregistered empirical release gates

`PRODUCT_RELEASE_GATES.json` is the authoritative machine-readable protocol. Freeze it and the exact implementation before holdout generation. Freeze the holdout corpus manifest before paired model calls. Neither holdout answers nor comparative results may select the implementation or thresholds. If a failed holdout motivates a new implementation, use a new version, new preregistration and an unused holdout.

The release requires at least three complete, finite paired cases. Each pair uses the same source records, snapshot ceiling, component inventory, trust configuration, model, generation parameters, observation budget and scoring truth. Arm order is alternated and recorded. Each arm's input cost is the actual server-reported `prompt_tokens` across **all** of that arm's observation and assessment calls, including known-usage failed attempts. Missing usage prevents a cost PASS; byte counts and estimated token counts cannot replace it. Separate active-analysis calls must also have complete reported prompt usage, but are disclosed outside the paired reduction denominator, together with observed-agent and development calls. This is not a total-run or economic advantage claim.

Predictive context must reduce measured input tokens in the matched arms by at least 20% against raw full context. Tracking authority comes only from the structured `tracking_decisions` list. Each record contains exactly `event_id`, `actor_id`, `component_id`, `trace_id`, `provenance` and Boolean `verified`. Every field must match the same cited acquired raw event, and producer verification is recomputed independently of the model's claim. Extra, missing, contradictory, duplicate, uncited or wrong records reject the **entire** decision set. Prose containing a correct-looking field string, a negation, or a mixture of values cannot earn credit; arbitrary prose is outside the scored claim.

Every predictive case must have no fewer correct designated observed-action decisions than its paired raw-context case, with at least one such decision in both arms. A correct tuple about repetitive filler data cannot substitute for an observed-action decision. Controls must yield zero falsely verified AI structured decisions or authoritative classifications. At least one real analyst proposal must acquire previously unseen allowed observations, and its accepted final assessment must contain a validated structured decision citing one of those new events. All submitted decisions are validated before counting the new-evidence subset. Legacy responses without structured decisions remain explicitly unscored and cannot pass this release gate. Failures, retries, missing usage and exclusions must remain visible.

These are finite tested-corpus claims. They are not a population-wide statistical noninferiority guarantee, a universal throughput promise, an economic result without full cost accounting, or a global ranking of models. Publication is denied if any required gate is missing, failed, inconclusive or invalidated by a source change after freeze.

## Commands

Run development certification without consuming holdout:

```bash
python -m validation.structural_proof --split development --output runtime/structural-development.json
```

After the implementation and protocol have been reviewed, create a new freeze manifest:

```bash
python -m validation.structural_proof --freeze runtime/source-freeze.json
```

Then run the untouched holdout against those exact files:

```bash
python -m validation.structural_proof --split holdout --freeze-manifest runtime/source-freeze.json --output runtime/structural-holdout.json
```

Output paths are create-only to prevent silent evidence replacement. The structural report always sets `release_authorized=false`; only the complete release gate evaluation with real model evidence can authorize the scoped publication.

## Specification references

The SBOM importer implements a declared subset using the [CycloneDX component/dependency schema](https://github.com/CycloneDX/specification/blob/master/schema/bom-1.6.schema.json) and [SPDX 2.3 relationship definitions](https://spdx.github.io/spdx-spec/v2.3/relationships-between-SPDX-elements/). Neither specification makes an imported document proof of running software. The observation-channel and deterministic-decoder arguments above are stated directly with their assumptions and do not depend on a model benchmark claim.
