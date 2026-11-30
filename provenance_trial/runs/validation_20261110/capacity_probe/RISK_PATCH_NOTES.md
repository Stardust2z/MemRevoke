# Retrieval capacity correction — 2026-11-10

Only `risk_ledger.py` is a proposed core-file change in this directory. Other core files are isolated copies for running tests and must not replace the independently edited main files.

## Confirmed defects before this patch

The first 11 retrieval tests yielded 8 passes and 3 failures:

1. A held newest lineage continued occupying a capacity-1 pool, so retrieval returned nothing although a clean source existed.
2. A held summary depending on both a clean source and a suspicious source could hide the clean source from a capacity-2 pool.
3. A plan saying only `Approved.` counted as covering both sources it had read, displacing one source's actual information.

## Patch behavior

- Replacement chains retain the original logical sequence position; capacity remains unchanged.
- Source coverage is established from actual content. Original source nodes cover themselves. `raw_evidence_v1` / `llm_summary_v1` nodes cover their ancestors only if their content satisfies the same exact source-preservation predicate. `merge_facts_v1` covers an original source only if that source contains solely `facts` and all its fields and values are retained. Conflicting values or omitted additional text do not count as complete coverage. Arbitrary notes, decisions, and task outputs claim no source coverage; they can fill unused capacity after represented source content.
- Held nodes never enter the readable pool. The algorithm excludes existing holds, scores unheld flags, applies any further holds, and refills. Each nonfinal pass adds a hold, so it terminates within the number of open flags plus one. Refilled flagged sources are reassessed before delivery.
- Pending read receipts mentioning the newly held lineage or evidence anchors remain rejected. Holds are never released by refill or score decay.

## Risk-score semantics

`VERSION` changes from `lineage_rule_v2` to `lineage_rule_v3`; `pool_policy` becomes `replacement_stable_verified_coverage_v3`.

Formula coefficients and hold thresholds are unchanged. Inputs change because coverage is now verified and held nodes are removed from the delivered pool. Unheld flags are scored against each current refill candidate pool. Already-held flags retain potential-risk scoring against the unfiltered candidate pool; newly triggered profiles retain their triggering score in that assessment. Trigger scores, terms, pool IDs, and refill-pass number are permanently recorded in `risk_hold_applied` audit records.

`retrieval_pool_ids` is the final readable pool. `risk_candidate_pool_ids` is the pre-hold candidate pool. Each profile's existing `pool_affected_count` belongs to the pool used for its risk score; the new `readable_pool_affected_count` explicitly describes the final readable pool. `hold_refill_passes` and `score_basis` make the distinction visible. Scores remain uncalibrated policy signals, not probabilities or causal effects.

## Validation

- All 14 new retrieval tests pass, including actual independent information preservation, two successive repairs, bounded overflow, revocation, hold refill, cascading flagged-source refill, conflicting merges, and omitted source context.
- Of 16 existing risk tests, 15 pass with the isolated copied core files. `test_flag_raised_during_model_call_rejects_write` rejects unsafe access but raises `MemoryUnavailable` rather than its expected `StaleRead` because the copied `llm_bridge.py` enters raw fallback after an in-flight hold. This is outside this risk-only patch and should be rerun against the main agent's concurrent bridge repair.
- No model calls were made.

The earlier read-only historical probe showed that the previously delivered pool strategy restored source-C visibility in four old capacity-12/idle round-8 states; round-12 states still exceed the retained-source capacity. This probe is not task-success evidence and is not a rerun of the new v3 patch. Original historical database SHA-256 hashes were unchanged.
