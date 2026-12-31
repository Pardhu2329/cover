"""Community policy-pack portal tests (P4-09): validation, copy, review, CLI, web."""
from __future__ import annotations

import json
import threading
import urllib.parse
import urllib.request

import pytest
import yaml
from click.testing import CliRunner

from cover.cli import cli
from cover.policy_portal import (
    PolicySubmissionError,
    get_submission,
    list_submissions,
    review_submission,
    submit_pack,
)
from cover.store import Store
from cover.web import make_server, render_contribute


def _make_pack(tmp_path, name="pack.yaml", *, citation="Items may be returned within 5 days of delivery for a refund."):
    snap = tmp_path / "snap.html"
    snap.write_text(f"<html><body><blockquote>{citation}</blockquote></body></html>", encoding="utf-8")
    pack = {
        "pack_version": 1,
        "policies": [
            {
                "key": "merchantx:categoryx",
                "merchant": "merchantx",
                "category": "categoryx",
                "precedence": 95,
                "versions": [
                    {
                        "version": 1,
                        "effective_from": "2027-01-01",
                        "return_days": 5,
                        "return_type": "refund",
                        "start_anchor": "delivery_date",
                        "source_url": "https://merchantx.example/returns",
                        "citation": citation,
                        "snapshot_path": "snap.html",
                        "verified_on": "2027-01-01",
                        "ttl_days": 90,
                    }
                ],
            }
        ],
    }
    path = tmp_path / name
    path.write_text(yaml.safe_dump(pack, sort_keys=False), encoding="utf-8")
    return path


def test_submit_copies_snapshots_and_lists(tmp_path):
    pack = _make_pack(tmp_path)
    subs = tmp_path / "submissions"
    meta = submit_pack(str(pack), submitted_by="Alice", note="test contribution", submissions_dir=str(subs))
    assert meta["state"] == "pending_review" and meta["versions"] == 1 and meta["policies"] == 1
    assert meta["submitted_by"] == "Alice"
    subdir = subs / meta["id"]
    assert (subdir / "pack.yaml").is_file()
    assert any((subdir / "snapshots").glob("*snap.html"))
    # copied pack validates independently after original is removed
    pack.unlink()
    (tmp_path / "snap.html").unlink()
    from cover.policies import validate_policy_pack

    assert validate_policy_pack(str(subdir / "pack.yaml"))["ok"] is True
    assert list_submissions(str(subs))[0]["id"] == meta["id"]
    assert list_submissions(str(subs), state="approved") == []
    assert get_submission(meta["id"], submissions_dir=str(subs))["state"] == "pending_review"
    assert get_submission("../evil", submissions_dir=str(subs)) is None


def test_invalid_pack_rejected(tmp_path):
    pack = _make_pack(tmp_path, citation="short")  # too-short, non-none citation -> warning only; make invalid missing snapshot
    raw = yaml.safe_load(pack.read_text(encoding="utf-8"))
    raw["policies"][0]["versions"][0]["snapshot_sha256"] = "deadbeef"
    pack.write_text(yaml.safe_dump(raw, sort_keys=False), encoding="utf-8")
    with pytest.raises(PolicySubmissionError) as e:
        submit_pack(str(pack), submissions_dir=str(tmp_path / "subs"))
    assert e.value.errors and "snapshot_sha256" in " ".join(e.value.errors)
    assert not (tmp_path / "subs").exists() or list((tmp_path / "subs").iterdir()) == []


def test_review_approve_import_reject_and_id_validation(tmp_path):
    pack = _make_pack(tmp_path)
    subs = tmp_path / "subs"
    m1 = submit_pack(str(pack), submissions_dir=str(subs))
    db = tmp_path / "portal.db"
    store = Store(str(db))
    with pytest.raises(PolicySubmissionError):
        review_submission(m1["id"], approve=True, reviewer="", submissions_dir=str(subs), store=store)
    out = review_submission(m1["id"], approve=True, reviewer="Ravi", note="checked", submissions_dir=str(subs), store=store)
    assert out["state"] == "approved" and out["imported_versions"] == 1 and out["reviewer"] == "Ravi"
    assert store.scalar("SELECT COUNT(*) FROM policy_versions") == 1
    actions = [a["action"] for a in store.audit_list()]
    assert "policy.submission.imported" in actions and "policy.submission.reviewed" in actions
    with pytest.raises(PolicySubmissionError):
        review_submission(m1["id"], approve=False, reviewer="Ravi", submissions_dir=str(subs))
    s2 = Store(":memory:")
    m2 = submit_pack(str(pack), submitted_by="Bob", submissions_dir=str(subs))
    out2 = review_submission(m2["id"], approve=False, reviewer="Ravi", note="missing source", submissions_dir=str(subs), store=s2)
    assert out2["state"] == "rejected" and s2.scalar("SELECT COUNT(*) FROM policy_versions") == 0
    with pytest.raises(PolicySubmissionError):
        review_submission("sub_000000000000", approve=True, submissions_dir=str(subs))
    store.close()
    s2.close()


def test_portal_cli_submit_list_review(tmp_path, monkeypatch):
    subs = tmp_path / "subs"
    monkeypatch.setenv("COVER_SUBMISSIONS_DIR", str(subs))
    pack = _make_pack(tmp_path)
    db = tmp_path / "cli_portal.db"
    runner = CliRunner()
    r = runner.invoke(cli, ["policy", "submit", str(pack), "--submitted-by", "CLI User", "--json"], catch_exceptions=False)
    assert r.exit_code == 0, r.output
    meta = json.loads(r.output)
    sid = meta["id"]
    assert meta["state"] == "pending_review"
    r2 = runner.invoke(cli, ["policy", "submissions", "--state", "pending_review", "--json"], catch_exceptions=False)
    assert r2.exit_code == 0 and json.loads(r2.output)[0]["id"] == sid
    r3 = runner.invoke(
        cli,
        ["--db", str(db), "policy", "review-submission", sid, "--approve", "--reviewer", "Ops", "--note", "ok", "--import-to-db"],
        catch_exceptions=False,
    )
    assert r3.exit_code == 0 and "approved" in r3.output and "imported 1 version" in r3.output
    s = Store(str(db))
    assert s.scalar("SELECT COUNT(*) FROM policy_versions") == 1
    s.close()
    bad = _make_pack(tmp_path, name="bad.yaml")
    (tmp_path / "snap.html").unlink()
    r4 = runner.invoke(cli, ["policy", "submit", str(bad)], catch_exceptions=False)
    assert r4.exit_code != 0 and "pack is invalid" in r4.output


def test_web_contribute_render_and_approve(tmp_path):
    pack = _make_pack(tmp_path)
    subs = tmp_path / "subs"
    meta = submit_pack(str(pack), submitted_by="WebSubmitter", submissions_dir=str(subs))
    db = tmp_path / "webportal.db"
    s = Store(str(db))
    s.close()
    s = Store(str(db))
    html = render_contribute(s, submissions_dir=str(subs))
    assert "Contribute a policy pack" in html and meta["id"] in html and "WebSubmitter" in html
    s.close()
    srv = make_server(str(db), port=0, submissions_dir=str(subs))
    t = threading.Thread(target=srv.serve_forever, daemon=True)
    t.start()
    base = f"http://127.0.0.1:{srv.server_address[1]}"
    try:
        page = urllib.request.urlopen(base + "/contribute", timeout=10).read().decode("utf-8")
        assert meta["id"] in page
        data = urllib.parse.urlencode({"reviewer": "web-ops", "note": "looks good"}).encode()
        req = urllib.request.Request(base + f"/contribute/{meta['id']}/approve", data=data, method="POST")
        resp = urllib.request.urlopen(req, timeout=10).read().decode("utf-8")
        assert "approved" in resp
        s = Store(str(db))
        assert s.scalar("SELECT COUNT(*) FROM policy_versions") == 1
        s.close()
        assert get_submission(meta["id"], submissions_dir=str(subs))["state"] == "approved"
    finally:
        srv.shutdown()
        srv.server_close()
