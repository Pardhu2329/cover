"""Community policy-pack submission/review portal (P4-09).

A lightweight local workflow on top of the existing validated policy-pack format:
  * ``submit_pack`` validates a YAML pack (schema/citations/snapshots/hashes),
    copies the pack + referenced snapshots into an isolated submission directory,
    and records metadata with state ``pending_review``.
  * ``review_submission`` records a human approve/reject decision; approving can
    import the validated pack into a Store (audited). Never auto-approves.
  * Web UI /contribute lists submissions and lets an operator approve/reject.
"""
from __future__ import annotations

import json
import os
import re
import shutil
from pathlib import Path
from typing import Any

import yaml

from .policies import import_policy_pack, validate_policy_pack
from .util import harden_private_dir, new_id, utcnow

SUBMISSION_ID_RE = re.compile(r"^sub_[a-f0-9]{12}$")
MAX_PACK_BYTES = 2 * 1024 * 1024
MAX_SNAPSHOT_BYTES = 20 * 1024 * 1024


class PolicySubmissionError(ValueError):
    def __init__(self, message: str, *, errors: list[str] | None = None, warnings: list[str] | None = None) -> None:
        super().__init__(message)
        self.errors = errors or []
        self.warnings = warnings or []


def default_submissions_dir() -> str:
    return os.environ.get("COVER_SUBMISSIONS_DIR") or "policy_submissions"


def _safe_id(submission_id: str) -> str:
    if not SUBMISSION_ID_RE.match(str(submission_id or "")):
        raise PolicySubmissionError("invalid submission id")
    return submission_id


def _sub_dir(submissions_dir: str, submission_id: str) -> Path:
    return Path(submissions_dir) / _safe_id(submission_id)


def submit_pack(
    yaml_path: str,
    *,
    submitted_by: str | None = None,
    note: str | None = None,
    submissions_dir: str | None = None,
) -> dict[str, Any]:
    """Validate a pack and copy it (+ snapshots) into a pending-review submission."""
    src = Path(yaml_path)
    if not src.is_file():
        raise PolicySubmissionError(f"pack file not found: {yaml_path}")
    if src.stat().st_size > MAX_PACK_BYTES:
        raise PolicySubmissionError("pack YAML too large")
    validation = validate_policy_pack(str(src))
    if not validation["ok"]:
        raise PolicySubmissionError(
            f"pack is invalid ({len(validation['errors'])} error(s))",
            errors=validation["errors"],
            warnings=validation["warnings"],
        )
    try:
        doc = yaml.safe_load(src.read_text(encoding="utf-8")) or {}
    except Exception as exc:  # noqa: BLE001
        raise PolicySubmissionError(f"could not parse YAML: {type(exc).__name__}") from exc

    root = Path(submissions_dir or default_submissions_dir())
    harden_private_dir(root)
    submission_id = new_id("sub")
    dest = root / submission_id
    snap_dir = dest / "snapshots"
    snap_dir.mkdir(parents=True, exist_ok=False)
    harden_private_dir(dest)
    harden_private_dir(snap_dir)
    try:
        snap_idx = 0
        for group in doc.get("policies") or []:
            for ver in group.get("versions") or []:
                sp = ver.get("snapshot_path")
                if not sp:
                    continue
                orig = Path(sp)
                if not orig.is_absolute():
                    orig = (src.parent / sp).resolve()
                if not orig.is_file():
                    raise PolicySubmissionError(f"snapshot not found for {group.get('key')}@{ver.get('version')}: {sp}")
                if orig.stat().st_size > MAX_SNAPSHOT_BYTES:
                    raise PolicySubmissionError(f"snapshot too large: {sp}")
                sub_name = f"{snap_idx:03d}_{orig.name}"
                snap_idx += 1
                shutil.copyfile(orig, snap_dir / sub_name)
                ver["snapshot_path"] = f"snapshots/{sub_name}"
        pack_path = dest / "pack.yaml"
        pack_path.write_text(yaml.safe_dump(doc, sort_keys=False, allow_unicode=True), encoding="utf-8")
        copied_validation = validate_policy_pack(str(pack_path))
        if not copied_validation["ok"]:
            raise PolicySubmissionError(
                "copied pack failed validation",
                errors=copied_validation["errors"],
                warnings=copied_validation["warnings"],
            )
        meta: dict[str, Any] = {
            "id": submission_id,
            "state": "pending_review",
            "submitted_at": utcnow(),
            "submitted_by": (submitted_by or "").strip() or "anonymous",
            "note": (note or "").strip() or None,
            "source_filename": src.name,
            "policies": copied_validation["policies"],
            "versions": copied_validation["versions"],
            "warnings": copied_validation["warnings"],
            "pack_file": "pack.yaml",
            "reviewed_at": None,
            "reviewer": None,
            "review_note": None,
            "imported_versions": None,
        }
        (dest / "meta.json").write_text(json.dumps(meta, indent=2, sort_keys=True), encoding="utf-8")
        return meta
    except Exception:
        shutil.rmtree(dest, ignore_errors=True)
        raise


def list_submissions(submissions_dir: str | None = None, *, state: str | None = None) -> list[dict[str, Any]]:
    root = Path(submissions_dir or default_submissions_dir())
    if not root.exists():
        return []
    out: list[dict[str, Any]] = []
    for meta_path in root.glob("*/meta.json"):
        try:
            meta = json.loads(meta_path.read_text(encoding="utf-8"))
        except Exception:  # noqa: BLE001
            continue
        if state and meta.get("state") != state:
            continue
        out.append(meta)
    out.sort(key=lambda m: (str(m.get("submitted_at") or ""), str(m.get("id") or "")), reverse=True)
    return out


def get_submission(submission_id: str, *, submissions_dir: str | None = None) -> dict[str, Any] | None:
    root = Path(submissions_dir or default_submissions_dir())
    try:
        path = root / _safe_id(submission_id) / "meta.json"
    except PolicySubmissionError:
        return None
    if not path.is_file():
        return None
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except Exception:  # noqa: BLE001
        return None


def review_submission(
    submission_id: str,
    *,
    approve: bool,
    reviewer: str = "human",
    note: str | None = None,
    submissions_dir: str | None = None,
    store: Any = None,
    actor: str = "portal",
) -> dict[str, Any]:
    """Record a human review decision. Approval optionally imports the validated pack."""
    root = Path(submissions_dir or default_submissions_dir())
    sid = _safe_id(submission_id)
    dest = root / sid
    meta_path = dest / "meta.json"
    if not meta_path.is_file():
        raise PolicySubmissionError(f"submission not found: {sid}")
    meta = json.loads(meta_path.read_text(encoding="utf-8"))
    if meta.get("state") != "pending_review":
        raise PolicySubmissionError(f"submission is already {meta.get('state')}")
    if not str(reviewer or "").strip():
        raise PolicySubmissionError("reviewer is required")
    pack_file = str(meta.get("pack_file") or "pack.yaml")
    if pack_file != "pack.yaml":
        raise PolicySubmissionError("invalid pack path in submission metadata")
    pack_path = dest / "pack.yaml"
    imported_versions = None
    if approve:
        validation = validate_policy_pack(str(pack_path))
        if not validation["ok"]:
            raise PolicySubmissionError(
                "submission pack no longer validates; cannot approve",
                errors=validation["errors"],
                warnings=validation["warnings"],
            )
        if store is not None:
            rows = import_policy_pack(store, str(pack_path), actor=f"{actor}:{reviewer}")
            imported_versions = len(rows)
            store.audit(actor, "policy.submission.imported", "policy_submission", sid, {"reviewer": reviewer, "imported_versions": imported_versions})
    meta.update(
        {
            "state": "approved" if approve else "rejected",
            "reviewed_at": utcnow(),
            "reviewer": reviewer.strip(),
            "review_note": (note or "").strip() or None,
            "imported_versions": imported_versions,
        }
    )
    meta_path.write_text(json.dumps(meta, indent=2, sort_keys=True), encoding="utf-8")
    if store is not None:
        store.audit(actor, "policy.submission.reviewed", "policy_submission", sid, {"state": meta["state"], "reviewer": reviewer, "imported_versions": imported_versions})
    return meta
