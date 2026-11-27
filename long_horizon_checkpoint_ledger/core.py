"""Crash-safe append-only JSONL step ledger with SHA-256 artifact verification."""
import hashlib
import json
import os
import time
from dataclasses import asdict, dataclass, field
from typing import Any, Dict, List, Optional


def sha256_file(path: str) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as handle:
        while True:
            chunk = handle.read(65536)
            if not chunk:
                break
            h.update(chunk)
    return h.hexdigest()


@dataclass
class CheckpointEntry:
    seq: int
    run_id: str
    step_name: str
    idempotency_key: str
    state: Dict[str, Any]
    artifact_digests: Dict[str, str] = field(default_factory=dict)
    timestamp: float = field(default_factory=time.time)


@dataclass
class IntegrityReport:
    valid: bool
    verified_artifacts: int
    corrupted_paths: List[str]
    missing_paths: List[str]


class CheckpointLedger:
    """Append-only step journal with idempotent commits and artifact digest checks."""

    def __init__(self, ledger_dir: str, run_id: str):
        if not run_id:
            raise ValueError("run_id must be non-empty")
        self.ledger_dir = ledger_dir
        self.run_id = run_id
        os.makedirs(ledger_dir, exist_ok=True)
        self.journal_path = os.path.join(ledger_dir, f"{run_id}.jsonl")
        self.pointer_path = os.path.join(ledger_dir, f"{run_id}.pointer.json")
        self._entries: List[CheckpointEntry] = []
        self._seen_keys: Dict[str, CheckpointEntry] = {}
        self._load()

    def _load(self) -> None:
        if not os.path.exists(self.journal_path):
            return
        with open(self.journal_path, "r", encoding="utf-8") as handle:
            for line in handle:
                stripped = line.strip()
                if not stripped:
                    continue
                try:
                    raw = json.loads(stripped)
                    entry = CheckpointEntry(**raw)
                except (json.JSONDecodeError, TypeError):
                    # Ignore incomplete trailing line written right before a crash.
                    break
                self._entries.append(entry)
                self._seen_keys[entry.idempotency_key] = entry

    def commit_step(
        self,
        step_name: str,
        idempotency_key: str,
        state: Dict[str, Any],
        artifact_paths: Optional[List[str]] = None,
    ) -> CheckpointEntry:
        if not step_name or not idempotency_key:
            raise ValueError("step_name and idempotency_key are required")
        if idempotency_key in self._seen_keys:
            return self._seen_keys[idempotency_key]

        digests: Dict[str, str] = {}
        for path in artifact_paths or []:
            if not os.path.isfile(path):
                raise FileNotFoundError(f"Artifact does not exist: {path}")
            digests[os.path.abspath(path)] = sha256_file(path)

        entry = CheckpointEntry(
            seq=len(self._entries) + 1,
            run_id=self.run_id,
            step_name=step_name,
            idempotency_key=idempotency_key,
            state=dict(state),
            artifact_digests=digests,
        )
        line = json.dumps(asdict(entry), sort_keys=True) + "\n"
        with open(self.journal_path, "a", encoding="utf-8") as handle:
            handle.write(line)
            handle.flush()
            os.fsync(handle.fileno())

        tmp_ptr = self.pointer_path + ".tmp"
        with open(tmp_ptr, "w", encoding="utf-8") as handle:
            json.dump({"last_seq": entry.seq, "step_name": entry.step_name}, handle)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(tmp_ptr, self.pointer_path)

        self._entries.append(entry)
        self._seen_keys[idempotency_key] = entry
        return entry

    def entries(self) -> List[CheckpointEntry]:
        return list(self._entries)

    def resume_state(self) -> Dict[str, Any]:
        merged: Dict[str, Any] = {}
        for entry in self._entries:
            merged.update(entry.state)
        last_seq = self._entries[-1].seq if self._entries else 0
        last_step = self._entries[-1].step_name if self._entries else None
        return {"run_id": self.run_id, "last_seq": last_seq, "last_step": last_step, "state": merged}

    def verify_artifacts(self) -> IntegrityReport:
        latest_digests: Dict[str, str] = {}
        for entry in self._entries:
            latest_digests.update(entry.artifact_digests)

        corrupted: List[str] = []
        missing: List[str] = []
        verified = 0
        for path, expected in latest_digests.items():
            if not os.path.isfile(path):
                missing.append(path)
            elif sha256_file(path) != expected:
                corrupted.append(path)
            else:
                verified += 1
        return IntegrityReport(
            valid=(not corrupted and not missing),
            verified_artifacts=verified,
            corrupted_paths=corrupted,
            missing_paths=missing,
        )
