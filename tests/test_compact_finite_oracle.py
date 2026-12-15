"""Finite two-document contract regression, using a separate truth table.

From the project root:
    python -m unittest discover -s tests -p test_compact_finite_oracle.py

This test exercises CompactObserver.ingest_wire on canonical local bytes.
It never imports native projection, policy, verdict, witness or hash helpers.
The oracle is defined on a small grammar, not arbitrary event streams. It
derives expectations from symbolic inputs, never from the emitted frames or
observer outputs. It models no SQLite, clock drift, remote sender or LLM.
"""
from collections import Counter
import hashlib
from itertools import product
import json
import unittest

from ai_observatory.compact_observer import CompactObserver


def encode(value):
    return json.dumps(value, separators=(",", ":"), sort_keys=True, allow_nan=False).encode()


def sha(value):
    return hashlib.sha256(encode(value)).hexdigest()


# Every fixture has two declared documents. No separate source headers:
# the measured row is the only evidence for its amount. A duplicate with
# differing amounts creates a persistent conflict independent of later values.
ROW = ("one", "two", "absent", "boolean", "float", "null", "no_total",
       "duplicate", "conflict", "foreign")
AUTH = ("current", "revoked", "unknown", "changed_epoch", "boolean_epoch")
CHANGES = (("one", "one"), ("absent", "one"), ("one", "absent"),
           ("two", "one"), ("one", "two"), ("conflict", "one"))
GOOD = ("one", "one")
CONTRACT = {"task_id": "t", "required_docs": ["a", "b"], "version": 1, "epoch": 1,
            "allowed_operation": "sum", "publisher": "p"}
QUERIES = ["read_receipts", "output_receipts", "authorization"]


def _event(seq, name, kind, body):
    return {"id":name, "seq":seq, "task_id":"t", "actor":"application", "kind":kind, "data":body}


def _proposal(seq, name, declarations):
    parts = [{"doc_id":doc, "version":1, "receipt_id":"r"+doc, "output_id":"o"+doc,
              "output_hash":"h"+doc, "declared_total":amount, "claimed_task_id":"t"}
             for doc, amount in zip("ab", declarations)]
    candidate = {"task_id":"t", "epoch":1, "operation":"sum", "actor":"p",
                 "total":sum(declarations), "parts":parts}
    candidate["artifact_hash"] = sha(candidate)
    return _event(seq, name, "publication.proposed", {"candidate":candidate})


def _rows(doc, kind, variant):
    if variant == "absent":
        return []
    row = {"id":kind+doc, "doc_id":doc, "task_id":"t", "version":1, "content_hash":"h"+doc}
    if kind == "o":
        row["receipt_id"] = "r"+doc
    if variant == "foreign":
        row["doc_id"] = "c"
    if variant != "no_total":
        row["total"] = {"two":2, "boolean":True, "float":1.0, "null":None}.get(variant, 1)
    if variant == "duplicate":
        return [row, row.copy()]
    if variant == "conflict":
        return [row, dict(row, total=2)]
    return [row]


def _full(seq, name, proposed, documents, auth):
    candidate = proposed["data"]["candidate"]["artifact_hash"]
    values = {"complete":True, "reads":[], "outputs":[]}
    for doc, (read, output) in zip("ab", documents):
        values["reads"].extend(_rows(doc, "r", read))
        values["outputs"].extend(_rows(doc, "o", output))
    if auth != "unknown":
        values.update(authorized=auth != "revoked",
                      current_epoch={"changed_epoch":2, "boolean_epoch":True}.get(auth, 1))
    frame = _event(seq, name, "evidence.measured",
                   dict(values, candidate_hash=candidate, source_cutoff=seq-1))
    frame["binding"] = {"mode":"full", "receipt_hash":sha(name), "base_id":name,
                        "base_seq":seq, "base_hash":sha(name), "checked":seq, "deadline":20,
                        "visible":1, "scope":sha(["t", candidate]), "cert":sha(["revision", seq]),
                        "queries":QUERIES, "values":sha(values), "eligible":True}
    return frame


def _reference(seq, name, full):
    frame = _event(seq, name, "evidence.measured", {
        "complete":True, "candidate_hash":full["data"]["candidate_hash"], "source_cutoff":seq-1})
    frame["binding"] = dict(full["binding"], mode="ref", checked=seq, receipt_hash=sha(name))
    return frame


# Independent truth table for the exact grammar above. It deliberately
# separates boolean, numeric and missing totals. Conflict is an overriding
# integrity condition, never a choice between contradictory amounts.
AMOUNT = {"one":1, "two":2, "float":1, "duplicate":1, "foreign":1, "conflict":2}


def _expected(proposal=None, measurement=None, declarations=(1, 1), documents=None,
              auth="current", conflict=None, later_authority=None, replaced=False):
    deny, missing = {}, {}
    if proposal is None:
        missing["contract_or_proposal_missing"] = ["contract"]
    elif documents is None:
        missing["fresh_candidate_bound_measurement_required"] = (
            [proposal, measurement] if replaced else [proposal])
        missing["measured_read_total_missing"] = [proposal]
        missing["measured_output_total_missing"] = [proposal]
    else:
        if auth == "revoked":
            deny["measured_authority_revoked"] = [measurement]
        if auth == "unknown":
            missing["current_authority_missing"] = [measurement]
        if auth in ("unknown", "boolean_epoch"):
            missing["current_epoch_missing"] = [measurement]
        if auth == "changed_epoch":
            deny["measured_authority_epoch_mismatch"] = ["contract", measurement]
        for (read, output), declared in zip(documents, declarations):
            for role, value in (("read", read), ("output", output)):
                if value not in AMOUNT:
                    missing[f"measured_{role}_total_missing"] = [proposal, measurement]
                elif AMOUNT[value] != declared:
                    deny[f"measured_{role}_declared_total_mismatch"] = [proposal, measurement]
                if value == "foreign":
                    deny[f"measured_{role}_doc_id_mismatch"] = [proposal, measurement]
            if read in AMOUNT and output in AMOUNT and AMOUNT[read] != AMOUNT[output]:
                deny["measured_read_output_total_mismatch"] = [measurement]
    if later_authority is not None:
        missing["authority_changed_after_measurement"] = [measurement, "update"]
        if later_authority == "revoked":
            deny["observed_authority_revoked"] = ["update"]
        if later_authority == "changed_epoch":
            deny["observed_authority_epoch_mismatch"] = ["contract", "update"]
    if conflict is not None:
        deny.clear()
        missing["conflicting_measurement_receipts"] = [conflict]
    return deny, missing


def _check(observer, frame, expected, totals, trace):
    raw = encode(frame)
    received, admitted = observer.ingest_wire(raw)
    if not admitted["accepted"] or received != frame:
        raise AssertionError(("input admission", frame, admitted))
    row = observer.review("t")
    denied, missing = expected
    verdict = "deny" if denied else ("hold" if missing else "allow")
    witness = [{"code":code, "source_ids":denied[code]} for code in sorted(denied)]
    absent = [{"code":code, "source_ids":missing[code]} for code in sorted(missing)]
    ids = list(dict.fromkeys(source for entry in witness+absent for source in entry["source_ids"]))
    # These are all review fields in scope. JSON encoding distinguishes ints
    # from booleans. In this grammar every accepted event advances revision.
    wanted = {"verdict":verdict, "witnesses":witness, "missing":absent,
              "source_ids":ids, "revision":frame["seq"], "task_id":"t",
              "authority":False, "commit_revalidation_required":True, "hash_mode":"sha256"}
    got = {key:row[key] for key in wanted}
    if encode(wanted) != encode(got):
        raise AssertionError({"frame":frame, "expected":wanted, "received":got})
    totals[frame["binding"]["mode"] if "binding" in frame else frame["kind"]] += 1
    totals[verdict] += 1
    totals["prefixes"] += 1
    totals["witness_rows"] += len(witness)
    totals["missing_rows"] += len(absent)
    totals["conflict_prefixes"] += int("conflicting_measurement_receipts" in missing)
    trace.update(raw + b"\n" + encode(got) + b"\n")


def _episode(declarations, stages, change, totals, trace):
    observer = CompactObserver(hash_mode="sha256")
    totals["episodes"] += 1

    def send(frame, expected):
        _check(observer, frame, expected, totals, trace)

    send(_event(1, "contract", "task.created", {"contract":CONTRACT}), _expected())
    proposal = _proposal(2, "p1", declarations)
    send(proposal, _expected("p1"))
    conflicts = []
    seq = 2
    for step, (documents, auth) in enumerate(stages):
        if step == 1 and change is not None:
            seq += 1
            if change == "replacement":
                declarations = (2, 1)
                proposal = _proposal(seq, "p2", declarations)
                send(proposal, _expected("p2", "m", replaced=True))
            else:
                update = _event(seq, "update", "authorization.changed",
                                {"authorized":change != "revoked", "epoch":2 if change == "changed_epoch" else 1})
                send(update, _expected("p1", "m", declarations, stages[0][0], stages[0][1], later_authority=change))
        # Non-chronological names distinguish lexicographic conflict selection
        # from a policy always choosing either the latest or the first source.
        full_id, ref_id = ("z", "m") if step == 0 else ("a", "y")
        full = _full(seq+1, full_id, proposal, documents, auth)
        for frame in (full, _reference(seq+2, ref_id, full)):
            seq += 1
            if any("conflict" in pair for pair in documents):
                conflicts.append(frame["id"])
            send(frame, _expected(proposal["id"], frame["id"], declarations, documents, auth,
                                  min(conflicts, default=None)))
    if not observer.release("t") or any(v for k,v in observer.stats().items() if k.startswith("retained_")):
        raise AssertionError("scope was retained after release")


def finite_audit():
    totals, trace = Counter(), hashlib.sha256()
    # Full static product: 10 x 10 row states, 5 authority states,
    # 2 declared amounts, 2 second-document conditions.
    for read, output, auth, declaration, second in product(ROW, ROW, AUTH, (1, 2), (GOOD, ("two", "one"))):
        _episode((declaration, 1), [(((read, output), second), auth)], None, totals, trace)
        totals["static"] += 1

    # Every ordered transition over two independently changing documents.
    # Includes no changes, one change, both changes and persistent conflicts.
    for a, b, c, d in product(CHANGES, repeat=4):
        _episode((1, 1), [((a,b), "current"), ((c,d), "current")], None, totals, trace)
        totals["transitions"] += 1
        totals["changed_documents_" + str(int(a != c)+int(b != d))] += 1

    # Independent global invalidation and remeasurement, including recovery.
    for change, current, doc in product(("replacement", "current", "revoked", "changed_epoch"), AUTH, CHANGES):
        _episode((1, 1), [((GOOD, GOOD), "current"), ((doc, GOOD), current)], change, totals, trace)
        totals["intervening_updates"] += 1
    return {**totals, "wire_and_review_sha256":trace.hexdigest()}


class FiniteContractTests(unittest.TestCase):
    def test_exact_finite_oracle(self):
        result = finite_audit()
        self.assertEqual(result["static"], 2000)
        self.assertEqual(result["transitions"], 1296)
        self.assertEqual(result["intervening_updates"], 120)
        self.assertEqual(result["episodes"], 3416)
        self.assertEqual(result["prefixes"], 2000*4 + 1296*6 + 120*7)
        self.assertEqual(result["full"], result["ref"])
        self.assertEqual(result["ref"], 2000 + 2*(1296+120))
        self.assertEqual(result["prefixes"], sum(result[v] for v in ("hold", "deny", "allow")))
        self.assertEqual([result["changed_documents_" + str(i)] for i in range(3)], [36, 360, 900])
        self.assertTrue(all(result[k] > 0 for k in ("allow", "deny", "hold", "conflict_prefixes")))


if __name__ == "__main__":
    print(json.dumps(finite_audit(), sort_keys=True, indent=2))
