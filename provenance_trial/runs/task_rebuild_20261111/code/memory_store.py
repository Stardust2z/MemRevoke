"""Persistent provenance and fail-closed memory revocation, Python standard library.

Read edges record exposure, NOT semantic/causal attribution. Derivation output is
supplied by the caller; the included merge recipe is only a deterministic demo.
"""
from __future__ import annotations

import copy
import hashlib
import json
import sqlite3
import uuid
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path


def encode(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def checksum(value):
    return hashlib.sha256(encode(value).encode("utf-8")).hexdigest()


def evidence_text(inputs):
    """Lossless representation of the actual admitted original source contents."""
    return "\n\n".join("SOURCE " + item["id"] + "\n" + encode(item["content"]) for item in inputs)


def source_preserving_text(text, raw):
    """Admit lossless original units only; never claim paraphrase equivalence."""
    if not isinstance(text, str) or not raw:
        return False
    accepted = {evidence_text(raw)}
    if len(raw) == 1:
        content = raw[0]["content"]
        accepted.add(encode(content))
        if set(content) == {"text"} and content["text"] == content["text"].strip():
            accepted.add(content["text"])
    return text.strip() in accepted


def now():
    return datetime.now(timezone.utc).isoformat()


def new_id(prefix):
    return prefix + "_" + uuid.uuid4().hex


class MemoryUnavailable(ValueError):
    pass


class StaleRead(MemoryUnavailable):
    pass


def check_content(content):
    if not isinstance(content, dict) or not content:
        raise ValueError("content must be a nonempty JSON object")
    if "facts" in content:
        facts = content["facts"]
        if not isinstance(facts, dict) or any(
            not isinstance(k, str) or not isinstance(v, str) for k, v in facts.items()
        ):
            raise ValueError("facts must map strings to strings")
    if "text" in content and not isinstance(content["text"], str):
        raise ValueError("text must be a string")
    encode(content)  # reject objects that cannot be persisted as JSON


class MemoryStore:
    def __init__(self, path):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.db = sqlite3.connect(self.path, isolation_level=None, timeout=15)
        self.db.row_factory = sqlite3.Row
        self.db.execute("PRAGMA foreign_keys=ON")
        self.db.executescript("""
        CREATE TABLE IF NOT EXISTS sources(
            id TEXT PRIMARY KEY, origin TEXT NOT NULL, channel TEXT NOT NULL,
            trust_label TEXT NOT NULL, metadata TEXT NOT NULL, created_at TEXT NOT NULL,
            revoked_at TEXT
        );
        CREATE TABLE IF NOT EXISTS memories(
            seq INTEGER PRIMARY KEY AUTOINCREMENT, id TEXT UNIQUE NOT NULL,
            kind TEXT NOT NULL, content TEXT NOT NULL, content_hash TEXT NOT NULL,
            source_id TEXT REFERENCES sources(id), status TEXT NOT NULL
                CHECK(status IN ('active','revoked','quarantined','superseded')),
            recipe TEXT, replaces TEXT REFERENCES memories(id), created_at TEXT NOT NULL
        );
        CREATE TABLE IF NOT EXISTS edges(
            parent TEXT NOT NULL REFERENCES memories(id),
            child TEXT NOT NULL REFERENCES memories(id),
            relation TEXT NOT NULL CHECK(relation='read_exposure'),
            PRIMARY KEY(parent,child)
        );
        CREATE INDEX IF NOT EXISTS edges_children ON edges(parent);
        CREATE TABLE IF NOT EXISTS read_batches(
            id TEXT PRIMARY KEY, purpose TEXT NOT NULL, snapshot TEXT NOT NULL,
            snapshot_hash TEXT NOT NULL, status TEXT NOT NULL
                CHECK(status IN ('pending','consumed','rejected','failed')),
            created_at TEXT NOT NULL
        );
        CREATE TABLE IF NOT EXISTS audit(
            seq INTEGER PRIMARY KEY AUTOINCREMENT, at TEXT NOT NULL,
            operation TEXT NOT NULL, payload TEXT NOT NULL
        );
        CREATE TABLE IF NOT EXISTS model_calls(
            id TEXT PRIMARY KEY, batch_id TEXT UNIQUE NOT NULL REFERENCES read_batches(id),
            model_id TEXT NOT NULL, endpoint TEXT NOT NULL,
            request_json TEXT NOT NULL, request_hash TEXT NOT NULL,
            response_json TEXT, status TEXT NOT NULL
                CHECK(status IN ('started','generated','committed','rejected','error')),
            output_memory_id TEXT REFERENCES memories(id), error TEXT,
            created_at TEXT NOT NULL, finished_at TEXT
        );
        CREATE TABLE IF NOT EXISTS source_corrections(
            id TEXT PRIMARY KEY,
            old_memory_id TEXT UNIQUE NOT NULL REFERENCES memories(id),
            new_memory_id TEXT UNIQUE NOT NULL REFERENCES memories(id),
            reason TEXT NOT NULL, created_at TEXT NOT NULL
        );
        """)
        # Nullable on historical databases; normal reads retain their old policy.
        if "repair_target" not in {r[1] for r in self.db.execute("PRAGMA table_info(read_batches)")}:
            self.db.execute("ALTER TABLE read_batches ADD COLUMN repair_target TEXT REFERENCES memories(id)")
        if "evidence_anchors" not in {r[1] for r in self.db.execute("PRAGMA table_info(read_batches)")}:
            self.db.execute("ALTER TABLE read_batches ADD COLUMN evidence_anchors TEXT")
        if "content_policy" not in {r[1] for r in self.db.execute("PRAGMA table_info(read_batches)")}:
            self.db.execute("ALTER TABLE read_batches ADD COLUMN content_policy TEXT")
        self._repair_target = None
        self._evidence_anchors = None
        from risk_ledger import install_schema
        install_schema(self.db)

    def close(self):
        self.db.close()

    @contextmanager
    def transaction(self):
        nested = self.db.in_transaction
        savepoint = new_id("savepoint")
        self.db.execute(f"SAVEPOINT {savepoint}" if nested else "BEGIN IMMEDIATE")
        try:
            yield
        except BaseException:
            if nested:
                self.db.execute(f"ROLLBACK TO {savepoint}")
                self.db.execute(f"RELEASE {savepoint}")
            else:
                self.db.rollback()
            raise
        else:
            if nested:
                self.db.execute(f"RELEASE {savepoint}")
            else:
                self.db.commit()

    def audit(self, operation, payload):
        self.db.execute("INSERT INTO audit(at,operation,payload) VALUES(?,?,?)",
                        (now(), operation, encode(payload)))

    def _row(self, memory_id):
        row = self.db.execute("SELECT * FROM memories WHERE id=?", (memory_id,)).fetchone()
        if row is None:
            raise MemoryUnavailable(f"Unknown memory: {memory_id}")
        return row

    def _ancestors(self, memory_id):
        return self.db.execute("""
            WITH RECURSIVE ancestors(id) AS (
                SELECT ? UNION SELECT e.parent FROM edges e JOIN ancestors a ON e.child=a.id
            ) SELECT m.* FROM memories m JOIN ancestors a ON m.id=a.id ORDER BY m.seq
        """, (memory_id,)).fetchall()

    def descendants(self, memory_id):
        self._row(memory_id)
        rows = self.db.execute("""
            WITH RECURSIVE downstream(id) AS (
                SELECT ? UNION SELECT e.child FROM edges e JOIN downstream d ON e.parent=d.id
            ) SELECT m.* FROM memories m JOIN downstream d ON m.id=d.id ORDER BY m.seq
        """, (memory_id,)).fetchall()
        return [self._decode(row) for row in rows]

    def _assert_usable(self, memory_id):
        self._row(memory_id)
        if self._repair_target:
            self._assert_repair_input(memory_id, self._repair_target)
        if self._evidence_anchors:
            self._assert_evidence_input(memory_id, self._evidence_anchors)
        for row in self._ancestors(memory_id):
            if row["status"] != "active":
                raise MemoryUnavailable(f"Inactive memory in lineage: {row['id']} ({row['status']})")
            if checksum(json.loads(row["content"])) != row["content_hash"]:
                raise MemoryUnavailable(f"Content hash mismatch: {row['id']}")
            if row["source_id"]:
                source = self.db.execute("SELECT revoked_at FROM sources WHERE id=?",
                                         (row["source_id"],)).fetchone()
                if source is None or source["revoked_at"]:
                    raise MemoryUnavailable(f"Source revoked: {row['source_id']}")
        from risk_ledger import RiskLedger
        RiskLedger(self).guard_locked(memory_id, include_capacity=not bool(self._repair_target or self._evidence_anchors))

    def _assert_repair_input(self, memory_id, target):
        if self._row(target)["status"] != "quarantined":
            raise MemoryUnavailable("Repair target must still be quarantined")
        allowed, version, history = set(), target, set()
        while version:
            if version in history:
                raise MemoryUnavailable("Replacement cycle in repair history")
            history.add(version)
            allowed.update(r["id"] for r in self._ancestors(version))
            version = self._row(version)["replaces"]
        allowed.discard(target)
        candidate, seen = memory_id, set()
        while candidate not in allowed:
            if candidate in seen:
                raise MemoryUnavailable("Replacement cycle in repair inputs")
            seen.add(candidate)
            candidate = self._row(candidate)["replaces"]
            if not candidate:
                raise MemoryUnavailable("Repair input is outside the target's recorded ancestry")

    @contextmanager
    def _repairing(self, target):
        previous = self._repair_target
        self._repair_target = target
        try:
            yield
        finally:
            self._repair_target = previous

    @contextmanager
    def _reading_evidence(self, anchors):
        """Read original evidence of admitted anchors, retaining all safety gates.

        Only original source nodes may use this scope. Anchors themselves must
        pass ordinary capacity (or the existing bounded repair scope). The scope
        is persisted in read receipts and independently rechecked on commit.
        """
        previous = self._evidence_anchors
        if anchors is not None:
            anchors = list(dict.fromkeys(anchors))
            if not anchors:
                raise ValueError("Evidence reads require nonempty anchor memories")
        self._evidence_anchors = anchors
        try:
            yield
        finally:
            self._evidence_anchors = previous

    def _assert_evidence_input(self, memory_id, anchors):
        if self._row(memory_id)["kind"] != "source":
            raise MemoryUnavailable("Evidence scope admits original source nodes only")
        previous = self._evidence_anchors
        self._evidence_anchors = None
        try:
            allowed = set()
            for anchor in anchors:
                self._assert_usable(anchor)
                allowed.update(r["id"] for r in self._ancestors(anchor) if r["kind"] == "source")
        finally:
            self._evidence_anchors = previous
        if memory_id not in allowed:
            raise MemoryUnavailable("Evidence input is outside the admitted anchors' ancestry")

    def raw_ancestors(self, memory_ids, *, strict=False):
        """Gate-read original sources of the supplied admissible memories.

        Strict mode never silently drops an unavailable source. Expanding an
        admitted summary is not an unrestricted read of the historical database.
        """
        anchors = list(dict.fromkeys(memory_ids))
        if not anchors:
            if strict:
                raise MemoryUnavailable("No original-evidence anchors were supplied")
            return []
        roots = {}
        with self._reading_evidence(anchors):
            for mid in anchors:
                for row in self._ancestors(mid):
                    if row["kind"] == "source" and row["id"] not in roots:
                        try:
                            roots[row["id"]] = self.get(row["id"])
                        except MemoryUnavailable:
                            if strict:
                                raise
        if strict and not roots:
            raise MemoryUnavailable("No complete, usable original evidence is available")
        return list(roots.values())

    def _decode(self, row):
        value = dict(row)
        value["content"] = json.loads(value["content"])
        value["parents"] = [r[0] for r in self.db.execute(
            "SELECT parent FROM edges WHERE child=? ORDER BY rowid", (row["id"],))]
        value["source_ids"] = sorted({r["source_id"] for r in self._ancestors(row["id"])
                                      if r["source_id"]})
        return value

    def inspect(self, memory_id):
        """Administrative inspection, including inactive history. Never use as retrieval."""
        return self._decode(self._row(memory_id))

    def get(self, memory_id):
        rejection = None
        with self.transaction():
            try:
                self._assert_usable(memory_id)
            except MemoryUnavailable as exc:
                rejection = str(exc)
            else:
                result = self._decode(self._row(memory_id))
                from risk_ledger import RiskLedger
                RiskLedger(self).read_locked([memory_id], "get")
                try:
                    self._assert_usable(memory_id)
                except MemoryUnavailable as exc:
                    rejection = str(exc)
        if rejection:
            raise MemoryUnavailable(rejection)
        return result

    def retrieve(self, query="", limit=20):
        if limit < 1:
            raise ValueError("limit must be positive")
        result = []
        with self.transaction():
            from risk_ledger import RiskLedger
            ledger = RiskLedger(self)
            assessment = ledger._assess_locked()
            if assessment is not None:
                candidates = assessment["retrieval_pool_ids"]
            else:
                rows, parents, ordered, usable = ledger._graph()
                matches = {row["id"] for row in rows if row["id"] in usable and
                           query.casefold() in row["content"].casefold()}
                candidates, _, _ = ledger._retrieval_pool(rows, parents, ordered, matches, limit)
            for memory_id in candidates:
                row = self._row(memory_id)
                if query.casefold() not in row["content"].casefold():
                    continue
                try:
                    self._assert_usable(row["id"])
                except MemoryUnavailable:
                    continue
                result.append(self._decode(row))
                if len(result) >= limit:
                    break
            from risk_ledger import RiskLedger
            RiskLedger(self).read_locked([m["id"] for m in result], "retrieve")
            allowed = []
            for item in result:
                try:
                    self._assert_usable(item["id"])
                except MemoryUnavailable:
                    continue
                allowed.append(item)
            result = allowed
        return result

    def add_source(self, origin, content, channel="file", trust_label="unknown", metadata=None):
        check_content(content)
        if not origin.strip():
            raise ValueError("origin is required")
        sid, mid = new_id("src"), new_id("mem")
        with self.transaction():
            self.db.execute("INSERT INTO sources VALUES(?,?,?,?,?,?,NULL)",
                            (sid, origin, channel, trust_label, encode(metadata or {}), now()))
            self.db.execute("""INSERT INTO memories
                (id,kind,content,content_hash,source_id,status,created_at)
                VALUES(?,?,?,?,?,'active',?)""",
                (mid, "source", encode(content), checksum(content), sid, now()))
            self.audit("source_added", {"source_id": sid, "memory_id": mid,
                                        "origin": origin, "channel": channel, "trust_label": trust_label})
        return {"source_id": sid, "memory_id": mid}

    def _current_version(self, memory_id):
        """Resolve explicit replacements only, never infer semantic equivalence."""
        seen = set()
        while True:
            self._row(memory_id)
            if memory_id in seen:
                raise MemoryUnavailable("Replacement cycle")
            seen.add(memory_id)
            successors = self.db.execute("SELECT id FROM memories WHERE replaces=?", (memory_id,)).fetchall()
            if len(successors) > 1:
                raise MemoryUnavailable("Ambiguous replacement history")
            if not successors:
                return memory_id
            memory_id = successors[0][0]

    def _correction_scope(self, root_id):
        """Include derived replacement tails created after an earlier withdrawal.

        Source-version links are administrative, not exposure edges. They must
        not make revoking an old source revoke its corrected source version.
        """
        self._row(root_id)
        rows = self.db.execute("SELECT * FROM memories ORDER BY seq").fetchall()
        children = {}
        for edge in self.db.execute("SELECT parent,child FROM edges"):
            children.setdefault(edge[0], []).append(edge[1])
        for row in rows:
            if row["replaces"] and row["kind"] != "source":
                children.setdefault(row["replaces"], []).append(row["id"])
        pending, seen = [root_id], set()
        while pending:
            mid = pending.pop()
            if mid not in seen:
                seen.add(mid)
                pending.extend(children.get(mid, []))
        return [self._decode(row) for row in rows if row["id"] in seen]

    def correct_source(self, old_memory_id, content, *, reason, rebuild=True, builders=None):
        """Accept a caller-supplied full source revision; this does not judge truth.

        Creating the revision and invalidating old dependents is atomic. Rebuild
        is resumable and conservative: unsupported/failed nodes stay isolated.
        """
        check_content(content)
        if not isinstance(reason, str) or not reason.strip():
            raise ValueError("A correction reason is required")
        if type(rebuild) is not bool or (not rebuild and builders):
            raise ValueError("Use rebuild=True with builders, or defer rebuilding")
        content = copy.deepcopy(content)
        with self.transaction():
            old = self._row(old_memory_id)
            if old["kind"] != "source" or not old["source_id"]:
                raise ValueError("Correct an original source memory, not a derived memory")
            if self._current_version(old_memory_id) != old_memory_id:
                raise ValueError("Source already corrected; submit the revision against its latest version")
            if old["status"] not in ("active", "revoked"):
                raise ValueError("Source is not eligible for correction")
            if checksum(json.loads(old["content"])) != old["content_hash"]:
                raise MemoryUnavailable("Cannot correct a tampered source history")
            if checksum(content) == old["content_hash"]:
                raise ValueError("Correction content is unchanged")
            source = self.db.execute("SELECT * FROM sources WHERE id=?", (old["source_id"],)).fetchone()
            affected = self._correction_scope(old_memory_id)
            revision = self.add_source(source["origin"], content, channel=source["channel"],
                                       trust_label=source["trust_label"], metadata=json.loads(source["metadata"]))
            self.db.execute("UPDATE memories SET replaces=? WHERE id=?", (old_memory_id, revision["memory_id"]))
            withdrawal = self.revoke(source_id=old["source_id"], reason=reason)
            # A previous revoke/rebuild may have produced current versions that
            # no longer read the withdrawn source. They also need correction.
            ordinary = {change["id"] for change in withdrawal["changes"]}
            extra = []
            for memory in affected:
                if memory["id"] not in ordinary and memory["status"] == "active":
                    self.db.execute("UPDATE memories SET status='quarantined' WHERE id=?", (memory["id"],))
                    extra.append({"id": memory["id"], "old_status": "active", "status": "quarantined"})
            affected_ids = [memory["id"] for memory in affected]
            rejected = []
            for batch in self.db.execute("SELECT id,snapshot,evidence_anchors FROM read_batches WHERE status='pending'").fetchall():
                read_ids = {item["id"] for item in json.loads(batch["snapshot"])}
                anchors = set(json.loads(batch["evidence_anchors"])) if batch["evidence_anchors"] else set()
                if set(affected_ids) & (read_ids | anchors):
                    self.db.execute("UPDATE read_batches SET status='rejected' WHERE id=?", (batch["id"],))
                    rejected.append(batch["id"])
            self.audit("correction_invalidated", {"changes": extra, "rejected_read_batches": rejected})
            cid = new_id("correction")
            self.db.execute("INSERT INTO source_corrections VALUES(?,?,?,?,?)",
                            (cid, old_memory_id, revision["memory_id"], reason, now()))
            self.audit("source_corrected", {"correction_id": cid, "old_memory_id": old_memory_id,
                "new_memory_id": revision["memory_id"], "old_source_id": old["source_id"],
                "new_source_id": revision["source_id"], "reason": reason,
                "old_content_hash": old["content_hash"], "new_content_hash": checksum(content),
                "affected_memory_ids": affected_ids})
        result = {"correction_id": cid, "old_memory_id": old_memory_id,
                  "old_source_id": old["source_id"], "new_memory_id": revision["memory_id"],
                  "new_source_id": revision["source_id"], "affected_memory_ids": affected_ids,
                  "revocation": withdrawal, "rebuild": None}
        if rebuild:
            result["rebuild"] = self.rebuild(old_memory_id, builders=builders)
        remaining = [mid for mid in affected_ids if self._row(mid)["status"] == "quarantined"]
        result["remaining_quarantined_ids"] = remaining
        revision_live = self._row(revision["memory_id"])["status"] == "active"
        result["status"] = ("complete" if not remaining and revision_live else
                            "partial" if rebuild else "pending_rebuild")
        return result

    def begin_read(self, memory_ids, purpose="derive"):
        ids = list(dict.fromkeys(memory_ids))
        if not ids:
            raise ValueError("A derived memory requires at least one recorded input")
        bid = new_id("read")
        rejection = None
        with self.transaction():
            snapshot = []
            try:
                for mid in ids:
                    self._assert_usable(mid)
                    row = self._row(mid)
                    snapshot.append({"id": mid, "content": json.loads(row["content"]),
                                     "content_hash": row["content_hash"]})
            except MemoryUnavailable as exc:
                rejection = str(exc)
            else:
                self.db.execute("""INSERT INTO read_batches
                    (id,purpose,snapshot,snapshot_hash,status,created_at,repair_target,evidence_anchors,content_policy)
                    VALUES(?,?,?,?,?,?,?,?,?)""",
                    (bid, purpose, encode(snapshot), checksum(snapshot), "pending", now(), self._repair_target,
                     encode(self._evidence_anchors) if self._evidence_anchors else None,
                     "lossless_source_units_v2" if purpose == "llm_summary_v1" else None))
                self.audit("read_started", {"batch_id": bid, "input_ids": ids,
                    "snapshot_hash": checksum(snapshot), "purpose": purpose, "repair_target": self._repair_target,
                    "evidence_anchors": self._evidence_anchors,
                    "content_policy": "lossless_source_units_v2" if purpose == "llm_summary_v1" else None})
                from risk_ledger import RiskLedger
                RiskLedger(self).read_locked(ids, "begin_read")
                if self.db.execute("SELECT status FROM read_batches WHERE id=?", (bid,)).fetchone()[0] != "pending":
                    rejection = "Risk threshold reached by this read; batch rejected before model execution"
                else:
                    try:
                        for mid in ids:
                            self._assert_usable(mid)
                    except MemoryUnavailable as exc:
                        rejection = str(exc)
                        self.db.execute("UPDATE read_batches SET status='rejected' WHERE id=?", (bid,))
        if rejection:
            raise MemoryUnavailable(rejection)
        return {"batch_id": bid, "inputs": copy.deepcopy(snapshot)}

    def commit_derivation(self, batch_id, content, kind="summary", recipe=None, replaces=None, model_call_id=None):
        check_content(content)
        if kind not in ("summary", "plan", "note"):
            raise ValueError("kind must be summary, plan or note")
        rejection = None
        mid = new_id("mem")
        with self.transaction():
            batch = self.db.execute("SELECT * FROM read_batches WHERE id=?", (batch_id,)).fetchone()
            if batch is None or batch["status"] != "pending":
                raise StaleRead("Read batch is missing or no longer pending")
            snapshot = json.loads(batch["snapshot"])
            try:
                if checksum(snapshot) != batch["snapshot_hash"]:
                    raise MemoryUnavailable("Read snapshot hash mismatch")
                anchors = json.loads(batch["evidence_anchors"]) if batch["evidence_anchors"] else None
                if anchors is not None and (not isinstance(anchors, list) or not anchors or
                        any(not isinstance(anchor, str) for anchor in anchors)):
                    raise MemoryUnavailable("Malformed original-evidence anchors")
                with self._repairing(batch["repair_target"]), self._reading_evidence(anchors):
                    for item in snapshot:
                        self._assert_usable(item["id"])
                        if self._row(item["id"])["content_hash"] != item["content_hash"]:
                            raise MemoryUnavailable("Input changed after read")
                if batch["repair_target"] and replaces != batch["repair_target"]:
                    raise MemoryUnavailable("Repair output must replace its declared target")
                if recipe == 'raw_evidence_v1' and (content != {'text': evidence_text(snapshot)} or
                        any(self._row(i['id'])['kind'] != 'source' for i in snapshot)):
                    raise MemoryUnavailable('Evidence fallback must exactly preserve admitted original sources')
                if replaces and self._row(replaces)["status"] != "quarantined":
                    raise MemoryUnavailable("Only quarantined memories may be replaced")
                if recipe in ("llm_summary_v1", "llm_task_v1"):
                    call = self.db.execute("SELECT * FROM model_calls WHERE id=?", (model_call_id,)).fetchone()
                    if call is None or call["batch_id"] != batch_id or call["status"] != "generated":
                        raise MemoryUnavailable("LLM output requires its recorded completed model call")
                if recipe == "llm_summary_v1":
                    if batch["content_policy"] != "lossless_source_units_v2":
                        raise MemoryUnavailable("Summary requires a source-preservation read policy")
                    originals = {}
                    for item in snapshot:
                        for row in self._ancestors(item["id"]):
                            if row["kind"] == "source":
                                originals.setdefault(row["id"], {"id": row["id"],
                                    "content": json.loads(row["content"]), "content_hash": row["content_hash"]})
                    if set(content) != {"text"} or not source_preserving_text(content.get("text"), list(originals.values())):
                        raise MemoryUnavailable("Summary does not preserve complete original source units")
            except MemoryUnavailable as exc:
                rejection = str(exc)
                self.db.execute("UPDATE read_batches SET status='rejected' WHERE id=?", (batch_id,))
                self.audit("derivation_rejected", {"batch_id": batch_id, "reason": rejection})
            else:
                self.db.execute("""INSERT INTO memories
                    (id,kind,content,content_hash,status,recipe,replaces,created_at)
                    VALUES(?,?,?,?,'active',?,?,?)""",
                    (mid, kind, encode(content), checksum(content), recipe, replaces, now()))
                for item in snapshot:
                    self.db.execute("INSERT INTO edges VALUES(?,?,'read_exposure')", (item["id"], mid))
                self.db.execute("UPDATE read_batches SET status='consumed' WHERE id=?", (batch_id,))
                if replaces:
                    self.db.execute("UPDATE memories SET status='superseded' WHERE id=?", (replaces,))
                if model_call_id:
                    self.db.execute("""UPDATE model_calls SET status='committed',output_memory_id=?,finished_at=?
                                       WHERE id=?""", (mid, now(), model_call_id))
                self.audit("derivation_committed", {"batch_id": batch_id, "memory_id": mid,
                    "input_ids": [i["id"] for i in snapshot], "content_hash": checksum(content),
                    "recipe": recipe, "replaces": replaces})
        if rejection:
            raise StaleRead(rejection)
        return mid

    def derive_merge(self, memory_ids, kind="summary", replaces=None):
        receipt = self.begin_read(memory_ids, purpose="merge_facts_v1")
        merged = {}
        try:
            for item in receipt["inputs"]:
                if not isinstance(item["content"].get("facts"), dict):
                    raise ValueError("merge_facts_v1 requires structured facts inputs")
                merged.update(item["content"]["facts"])
            return self.commit_derivation(receipt["batch_id"], {"facts": merged},
                                          kind=kind, recipe="merge_facts_v1", replaces=replaces)
        except Exception:
            with self.transaction():
                self.db.execute("UPDATE read_batches SET status='failed' WHERE id=? AND status='pending'",
                                (receipt["batch_id"],))
                self.audit("merge_failed", {"batch_id": receipt["batch_id"]})
            raise

    def derive_evidence(self, memory_ids, kind="summary", replaces=None, *, anchors=None):
        with self._reading_evidence(anchors):
            receipt = self.begin_read(memory_ids, purpose="raw_evidence_v1")
            return self.commit_derivation(receipt["batch_id"], {"text": evidence_text(receipt["inputs"])},
                kind=kind, recipe="raw_evidence_v1", replaces=replaces)

    def revoke(self, *, memory_id=None, source_id=None, reason):
        if bool(memory_id) == bool(source_id):
            raise ValueError("Specify exactly one of memory_id or source_id")
        if not reason.strip():
            raise ValueError("A revocation reason is required")
        with self.transaction():
            if source_id:
                exists = self.db.execute("SELECT id FROM sources WHERE id=?", (source_id,)).fetchone()
                if not exists:
                    raise ValueError("Unknown source")
                roots = [r[0] for r in self.db.execute(
                    "SELECT id FROM memories WHERE source_id=?", (source_id,))]
                self.db.execute("UPDATE sources SET revoked_at=COALESCE(revoked_at,?) WHERE id=?",
                                (now(), source_id))
            else:
                self._row(memory_id)
                roots = [memory_id]
            affected = {}
            for root in roots:
                affected.update({m["id"]: m for m in self.descendants(root)})
            changes = []
            for mid, old in affected.items():
                new = "revoked" if mid in roots else "quarantined"
                # Repeating withdrawal must not requeue superseded historical
                # versions and manufacture duplicate active replacements.
                if old["status"] == "revoked" or (mid not in roots and old["status"] == "superseded"):
                    new = old["status"]
                self.db.execute("UPDATE memories SET status=? WHERE id=?", (new, mid))
                changes.append({"id": mid, "old_status": old["status"], "status": new})
            rejected_batches = []
            for batch in self.db.execute("SELECT id,snapshot,evidence_anchors FROM read_batches WHERE status='pending'").fetchall():
                anchors = json.loads(batch["evidence_anchors"]) if batch["evidence_anchors"] else []
                if (any(item["id"] in affected for item in json.loads(batch["snapshot"])) or
                        any(anchor in affected for anchor in anchors)):
                    self.db.execute("UPDATE read_batches SET status='rejected' WHERE id=?", (batch["id"],))
                    rejected_batches.append(batch["id"])
            self.audit("revoked", {"source_id": source_id, "roots": roots,
                                   "reason": reason, "changes": changes,
                                   "rejected_read_batches": rejected_batches})
        return {"roots": roots, "changes": changes, "rejected_read_batches": rejected_batches}

    def rebuild(self, root_id, builders=None):
        """Topological, conservative rebuild using supported recipes and usable parents.

        Old polluted output is never supplied to the builder. Failed/unsupported
        nodes stay isolated. Partial success is explicit, not a global transaction.
        """
        replacements, skipped = {}, []
        builders = builders or {}
        correction = self.db.execute("SELECT 1 FROM source_corrections WHERE old_memory_id=?", (root_id,)).fetchone()
        targets = self._correction_scope(root_id) if correction else self.descendants(root_id)
        affected_ids = {item["id"] for item in targets}
        for old in targets:
            if old["status"] != "quarantined":
                continue
            if old["recipe"] not in ("merge_facts_v1", "raw_evidence_v1") and old["recipe"] not in builders:
                skipped.append({"id": old["id"], "reason": "unsupported_recipe"})
                continue
            with self._repairing(old["id"]):
                parents, omitted = [], []
                inputs = list(old["parents"])
                if correction:
                    # Restore only the corrected branch from older versions;
                    # do not resurrect unrelated inputs removed by withdrawal.
                    version, seen = old["replaces"], set()
                    while version:
                        if version in seen:
                            raise MemoryUnavailable("Replacement cycle in rebuild history")
                        seen.add(version)
                        previous = self.inspect(version)
                        inputs.extend(pid for pid in previous["parents"] if pid in affected_ids)
                        version = previous["replaces"]
                for pid in dict.fromkeys(inputs):
                    try:
                        candidate = self._current_version(replacements.get(pid, pid))
                        self.get(candidate)
                    except MemoryUnavailable:
                        omitted.append(pid)
                    else:
                        parents.append(candidate)
                parents = list(dict.fromkeys(parents))
                if correction and omitted:
                    skipped.append({"id": old["id"], "reason": "corrected_input_unavailable",
                                    "unavailable_parent_ids": omitted})
                    continue
                if not parents:
                    skipped.append({"id": old["id"], "reason": "no_usable_inputs"})
                    continue
                try:
                    if old["recipe"] == "merge_facts_v1":
                        mid = self.derive_merge(parents, kind=old["kind"], replaces=old["id"])
                    elif old["recipe"] == "raw_evidence_v1":
                        raw = self.raw_ancestors(parents, strict=True)
                        mid = self.derive_evidence([r["id"] for r in raw], kind=old["kind"], replaces=old["id"], anchors=parents)
                    else:
                        mid = builders[old["recipe"]](parents, old["kind"], old["id"])
                except (MemoryUnavailable, ValueError, OSError, RuntimeError) as exc:
                    skipped.append({"id": old["id"], "reason": str(exc)})
                else:
                    replacements[old["id"]] = mid
                    with self.transaction():
                        self.audit("rebuilt", {"old_id": old["id"], "new_id": mid,
                            "input_ids": self.inspect(mid)["parents"], "omitted_parent_ids": omitted,
                            "read_policy": "recorded_version_ancestry_without_capacity; holds_and_revocations_enforced"})
        result = {"replacements": replacements, "skipped": skipped}
        if correction:
            result["source_replacements"] = {root_id: self._current_version(root_id)}
        with self.transaction():
            self.audit("rebuild_finished", {"root_id": root_id, **result})
        return result

    def export(self):
        sources = []
        for row in self.db.execute("SELECT * FROM sources ORDER BY created_at"):
            item = dict(row)
            item["metadata"] = json.loads(item["metadata"])
            sources.append(item)
        memories = [self._decode(r) for r in self.db.execute("SELECT * FROM memories ORDER BY seq").fetchall()]
        audit = []
        for row in self.db.execute("SELECT * FROM audit ORDER BY seq"):
            item = dict(row)
            item["payload"] = json.loads(item["payload"])
            audit.append(item)
        return {"schema_version": 3, "sources": sources, "memories": memories,
                "source_corrections": [dict(r) for r in self.db.execute("SELECT * FROM source_corrections ORDER BY rowid")],
                "edges": [dict(r) for r in self.db.execute("SELECT * FROM edges ORDER BY rowid")],
                "read_batches": [{**dict(r), "snapshot": json.loads(r["snapshot"])}
                                 for r in self.db.execute("SELECT * FROM read_batches ORDER BY created_at")],
                "audit": audit,
                "model_calls": [dict(r) for r in self.db.execute("SELECT * FROM model_calls ORDER BY created_at")],
                "risk": {table: [dict(r) for r in self.db.execute(f'SELECT * FROM "{table}" ORDER BY rowid')]
                         for table in ("risk_runs", "risk_flags", "risk_reads", "risk_snapshots", "risk_outcomes")},
                "limits": "Exposure graph; admin audit retains revoked content; no semantic-erasure proof."}

    def mermaid(self):
        graph = self.export()
        lines = ["flowchart LR"]
        for item in graph["memories"]:
            mid = item["id"]
            lines.append(f'  {mid}["{mid[:12]} | {item["kind"]} | {item["status"]}"]')
        for edge in graph["edges"]:
            lines.append(f'  {edge["parent"]} -->|read exposure| {edge["child"]}')
        for item in graph["memories"]:
            if item["replaces"]:
                lines.append(f'  {item["replaces"]} -. replacement .-> {item["id"]}')
        return "\n".join(lines) + "\n"
