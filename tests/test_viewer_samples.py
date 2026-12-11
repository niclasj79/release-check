"""The samples embedded in viewer/index.html are current, signed and honest."""
from __future__ import annotations

import importlib.util
import json
import re
import shutil
from pathlib import Path

import pytest

# The samples are rebuilt from the demo .rl databases, which needs relate-db;
# the zero-db CI leg skips this module and the native leg runs it.
pytest.importorskip("relate")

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


def _banner_head(report: dict, verdict_status: str = "valid_trusted") -> str:
    """Run the viewer's own renderClaimBanner in node with stubs; return its headline."""
    import shutil as _sh
    import subprocess

    node = _sh.which("node")
    if not node:
        pytest.skip("node not installed")
    text = VIEWER.read_text(encoding="utf-8")
    start = text.index("  function renderClaimBanner() {")
    end = text.index("  function renderEvidence() {")
    script = (
        "const EXIT_CODES={GO:0,HOLD:2,NO_GO:3};const DEMO_FINGERPRINT='x';"
        "const CHECK_META={a:1,b:2,c:3,d:4,e:5};const escapeHtml=(s)=>s;"
        "let html='';const el={set innerHTML(v){html=v;}};"
        "const document={getElementById:()=>el};"
        f"const state={{report:{json.dumps(report)},verification:{{signed:true,status:'{verdict_status}',keyId:'k'}}}};"
        + text[start:end]
        + "renderClaimBanner();console.log(html+'|'+el.className);"
    )
    return subprocess.run([node, "-e", script], capture_output=True, text=True, check=True).stdout


def test_banner_ci_phrase_comes_from_the_report() -> None:
    base = {"verdict": "NO_GO"}
    assert "CI passed. Shipping blocked." in _banner_head({**base, "test_suite_status": {"total": 2, "passed": 2}})
    assert "CI passed" not in _banner_head({**base, "test_suite_status": {"total": 2, "passed": 1}})
    assert "CI passed" not in _banner_head(base)
    assert "Shipping blocked." in _banner_head(base)


RULES = ["unwaived_blockers", "artifact_provenance_drift", "stale_doc_claims",
         "superseded_references", "untested_risk_surface"]


def test_go_banner_needs_an_explicit_pass_for_every_rule() -> None:
    all_pass = {k: "PASS" for k in RULES}
    clear = _banner_head({"verdict": "GO", "evidence_states": all_pass, "not_checked": []})
    assert "Clear to ship. No blocking evidence found." in clear
    partial = _banner_head({"verdict": "GO", "evidence_states": {**all_pass, "stale_doc_claims": "UNKNOWN"},
                            "not_checked": ["stale_doc_claims"]})
    assert "Clear to ship" not in partial
    assert "No blocking evidence in what was checked. 1 rule not checked." in partial
    assert partial.strip().endswith("|claim-banner held")
    # empty and partial maps: missing rules are not checked
    empty = _banner_head({"verdict": "GO", "evidence_states": {}, "not_checked": []})
    assert "Clear to ship" not in empty and "5 rules not checked." in empty
    some = _banner_head({"verdict": "GO", "evidence_states": {k: "PASS" for k in RULES[:3]}})
    assert "Clear to ship" not in some and "2 rules not checked." in some
    # a rule only present in report.summary must also be explicit
    extra = _banner_head({"verdict": "GO", "evidence_states": all_pass, "summary": {"new_rule": 0}})
    assert "Clear to ship" not in extra and "1 rule not checked." in extra
    assert "Clear to ship" not in _banner_head({"verdict": "GO"})
