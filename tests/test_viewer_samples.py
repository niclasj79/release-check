"""The samples embedded in viewer/index.html are current, signed and honest."""
from __future__ import annotations

import importlib.util
import json
import re
import shutil
from pathlib import Path

import pytest

from release_check.receipt import verify_verdict_receipt

ROOT = Path(__file__).resolve().parents[1]
VIEWER = ROOT / "viewer" / "index.html"
BUILDER = ROOT / "viewer" / "build_samples.py"
DEMO_PUBLIC_KEY = ROOT / "demo" / "receipts" / "DEMO-public-key.pem"
DEMO_FINGERPRINT = "ed25519:06ba1ac841aee27a"
EXPECTED = {"failing": "NO_GO", "hold": "HOLD", "clean": "GO", "relate": "HOLD"}
BLOCK = re.compile(r'<script id="embeddedSamples" type="application/json">\n(.*?)\n</script>', re.S)


def _load_builder():
    spec = importlib.util.spec_from_file_location("viewer_build_samples", BUILDER)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _samples(path: Path) -> dict:
    return json.loads(BLOCK.search(path.read_text(encoding="utf-8")).group(1))


@pytest.fixture(scope="module")
def rebuilt(tmp_path_factory) -> Path:
    """Run the build script against a temp copy of the viewer, never the shipped file."""
    copy = tmp_path_factory.mktemp("viewer") / "index.html"
    shutil.copyfile(VIEWER, copy)
    builder = _load_builder()
    assert builder.main(["--viewer", str(copy)]) == 0
    return copy


@pytest.mark.parametrize("key", sorted(EXPECTED))
def test_each_sample_verifies_trusted_with_demo_key(rebuilt, key):
    envelope = _samples(rebuilt)[key]
    result = verify_verdict_receipt(envelope, trusted_keys=[DEMO_PUBLIC_KEY])
    assert result["status"] == "valid_trusted", result["reason"]
    assert envelope["key_id"] == DEMO_FINGERPRINT


@pytest.mark.parametrize("key", sorted(EXPECTED))
def test_each_sample_untrusted_without_anchor(rebuilt, key):
    result = verify_verdict_receipt(_samples(rebuilt)[key], trusted_keys=[])
    assert result["status"] == "valid_untrusted"


@pytest.mark.parametrize("key,verdict", sorted(EXPECTED.items()))
def test_sample_verdicts(rebuilt, key, verdict):
    assert _samples(rebuilt)[key]["payload"]["verdict"] == verdict


def test_samples_use_current_report_shape(rebuilt):
    for key, env in _samples(rebuilt).items():
        payload = env["payload"]
        assert set(payload["evidence_states"]) == set(payload["checks"]), key
        assert "not_checked" in payload, key
        sup = payload["checks"]["superseded_references"]
        assert {"review_candidates", "review_count", "class_counts"} <= set(sup), key
        for hit in sup["hits"] + sup["review_candidates"]:
            assert hit["replaced_by"], f"{key}: hit without replaced_by"


def test_relate_sample_is_a_recorded_trimmed_view(rebuilt):
    payload = _samples(rebuilt)["relate"]["payload"]
    sup = payload["checks"]["superseded_references"]
    full = payload["trimmed_view"]["full_counts"]
    assert payload["trimmed_view"]["trimmed"] is True
    assert full["citations"] == sum(sup["class_counts"].values()) == 584
    assert full["likely_conflicts_hold"] == sup["count"] == len(sup["hits"]) == 286
    assert full["review_candidates"] == sup["review_count"] == 298
    assert 0 < len(sup["review_candidates"]) < sup["review_count"]
    assert any(
        h["doc_path"] == "AGENTS.md"
        and h["superseded_decision_id"] == "ADR-0071"
        and h["line_number"] == 798
        and h["replaced_by"] == ["ADR-0512"]
        for h in sup["review_candidates"]
    )


def test_failing_sample_carries_the_revoked_waiver(rebuilt):
    payload = _samples(rebuilt)["failing"]["payload"]
    f01 = next(h for h in payload["checks"]["unwaived_blockers"]["hits"] if h["finding_id"] == "F-01")
    assert f01["waiver_context"]["waived_by"] == ["D-01"]
    assert f01["waiver_context"]["superseded_by"] == {"D-01": ["D-02"]}


def test_build_is_idempotent(rebuilt):
    builder = _load_builder()
    before = rebuilt.read_bytes()
    assert builder.main(["--viewer", str(rebuilt)]) == 0
    assert rebuilt.read_bytes() == before


def test_shipped_viewer_matches_a_fresh_build(rebuilt):
    assert _samples(VIEWER) == _samples(rebuilt), "viewer samples are stale: run viewer/build_samples.py"


def test_viewer_never_renders_governed_by_with_an_empty_id():
    text = VIEWER.read_text(encoding="utf-8")
    assert "governed by ${" not in text
    assert "Governing now" not in text
    assert "replacedByText(h)" in text  # supersession headline uses replaced_by, with an explicit fallback


def test_viewer_has_no_external_requests():
    text = VIEWER.read_text(encoding="utf-8")
    stripped = text.replace('href="https://github.com/niclasj79/release-check"', "")
    assert not re.search(r'(?:src|href)=["\']https?://', stripped)
    assert "http://" not in text.lower() and "https://" not in stripped.lower()
    assert VIEWER.stat().st_size < 600_000
