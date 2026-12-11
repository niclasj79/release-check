"""Zero-dependency stdlib importers for real-world engineering artifacts.

Turns standard artifacts teams already maintain — Markdown ADRs (both Relate
vault YAML frontmatter and MADR/Nygard Markdown), SARIF 2.1.0 security scans,
and JUnit XML test reports — directly into Release Check overlay entities so
``--from-git`` works with zero hand-written policy JSON.
"""
from __future__ import annotations

import hashlib
import json
import re
import xml.etree.ElementTree as ET
from pathlib import Path
from typing import Any, Iterable

_DEFAULT_ADR_DIRS: tuple[str, ...] = (
    "docs/adr",
    "docs/adrs",
    "docs/decisions",
    "adr",
    "adrs",
)

_FRONTMATTER_RE = re.compile(r"^---\r?\n(.*?)\r?\n---(?:\r?\n|$)", re.DOTALL)
_ADR_NUM_FILE_RE = re.compile(r"^(?:adr[-_])?(\d{3,5})[-_.]", re.IGNORECASE)
_ADR_REF_RE = re.compile(r"\bADR[-_ ]?0*(\d{1,5})\b", re.IGNORECASE)
_WIKI_ADR_RE = re.compile(r"adr/0*(\d{1,5})[-_]", re.IGNORECASE)
_BODY_SUPERSEDED_BY_RE = re.compile(
    r"(?:superseded\s+by|replaced\s+by)\s+(?:\[)?ADR[-_ ]?0*(\d{1,5})\b",
    re.IGNORECASE,
)
_BODY_SUPERSEDES_RE = re.compile(
    r"^\s*(?:supersedes|replaces)\s*:\s*(.+)$",
    re.IGNORECASE | re.MULTILINE,
)
_SECTION_TOKEN_RE = re.compile(
    r"\bADR[-_ ]?0*(?P<adr>\d{1,5})\b|(?:\u00a7|\u00c2\u00a7)\s*(?P<section>\d+(?:\.\d+)*)",
    re.IGNORECASE,
)
_HISTORICAL_LINE_RE = re.compile(r"\b(?:superseded|replaced|historical|formerly)\b", re.IGNORECASE)


def adr_section_references(text: str, *, fallback_adr: str = "", width: int = 4) -> list[str]:
    """Extract explicit section marks with an ADR context, never infer topics.

    ADR context lasts for a paragraph; an otherwise unqualified section can
    refer to the sole declared superseded ADR. Multiple old ADRs are ambiguous.
    Markdown links between the ADR label and section mark are allowed.
    """
    refs: set[str] = set()
    for paragraph in re.split(r"\n\s*\n", text):
        current = fallback_adr
        for token in _SECTION_TOKEN_RE.finditer(paragraph):
            if token.group("adr") is not None:
                current = _norm_adr_id(token.group("adr"), width)
            elif current:
                section = ".".join(str(int(n)) for n in token.group("section").split("."))
                refs.add(f"{current}\u00a7{section}")
    return sorted(refs)


def is_historical_reference(doc_path: str, line_text: str) -> bool:
    path = Path(doc_path.replace("\\", "/"))
    name = path.name.lower()
    historical_path = (
        name.startswith(("changelog", "history"))
        or bool(re.search(r"release[-_ ]?notes", name))
        or any(
            p.lower() in {"archive", "archives", "changelog", "changelogs"}
            or re.fullmatch(r"release[-_ ]?notes", p, re.IGNORECASE)
            for p in path.parts[:-1]
        )
    )
    return historical_path or bool(_HISTORICAL_LINE_RE.search(line_text))


def _norm_adr_id(num_str: str, width: int = 4) -> str:
    n = int(num_str)
    return f"ADR-{n:0{width}d}"


def _parse_yaml_frontmatter(block: str) -> dict[str, Any]:
    """Minimal stdlib YAML frontmatter parser for scalar keys and string lists."""
    data: dict[str, Any] = {}
    current_list_key: str | None = None
    for raw in block.splitlines():
        if not raw.strip() or raw.lstrip().startswith("#"):
            continue
        if current_list_key is not None and re.match(r"^\s+-\s+", raw):
            item = re.sub(r"^\s+-\s+", "", raw).strip().strip('"').strip("'")
            data.setdefault(current_list_key, []).append(item)
            continue
        current_list_key = None
        m = re.match(r"^([A-Za-z_][A-Za-z0-9_-]*)\s*:\s*(.*)$", raw)
        if not m:
            continue
        key, val = m.group(1), m.group(2).strip()
        if not val:
            data[key] = []
            current_list_key = key
        elif val.startswith("[") and val.endswith("]"):
            inner = val[1:-1].strip()
            items = [x.strip().strip('"').strip("'") for x in inner.split(",") if x.strip()]
            data[key] = items
        else:
            data[key] = val.strip('"').strip("'")
    return data


def discover_markdown_adrs_and_docs(
    repo_root: Path,
    *,
    adr_dirs: Iterable[str | Path] | None = None,
    scan_docs: bool = True,
) -> dict[str, Any]:
    """Auto-discover Markdown ADRs, ``SUPERSEDES`` chains, and doc ADR references.

    Supports both Relate's YAML-frontmatter Markdown vault format
    (``docs/adr/NNNN-*.md`` with ``SUPERSEDES:`` / ``REFERENCES:``) and standard
    MADR/Nygard Markdown ADRs (``Status: Superseded by ADR-NNNN``).
    """
    root = repo_root.resolve()
    search_dirs: list[Path] = []
    if adr_dirs:
        for d in adr_dirs:
            p = Path(d)
            resolved = p if p.is_absolute() else (root / p)
            if not resolved.is_dir():
                raise FileNotFoundError(f"ADR directory not found: {resolved}")
            search_dirs.append(resolved)
    else:
        for rel in _DEFAULT_ADR_DIRS:
            cand = root / rel
            if cand.is_dir():
                search_dirs.append(cand)

    if not search_dirs:
        return {"decisions": [], "doc_claims": []}

    adr_files: list[Path] = []
    seen_paths: set[Path] = set()
    for d in search_dirs:
        for md in sorted(d.glob("*.md")):
            if md.name.lower() in ("readme.md", "index.md", "template.md", "0000-template.md"):
                continue
            if md not in seen_paths:
                seen_paths.add(md)
                adr_files.append(md)

    if not adr_files:
        return {"decisions": [], "doc_claims": []}

    # Determine zero-padding width from filenames (default 4, e.g. ADR-0011)
    widths = [
        len(m.group(1))
        for p in adr_files
        for m in [_ADR_NUM_FILE_RE.match(p.name)]
        if m
    ]
    pad_width = max(widths) if widths else 4

    decisions_by_id: dict[str, dict[str, Any]] = {}
    decision_bodies: dict[str, str] = {}
    supersedes_pairs: list[tuple[str, str]] = []

    for md_path in adr_files:
        text = md_path.read_text(encoding="utf-8", errors="ignore")
        fm_match = _FRONTMATTER_RE.match(text)
        fm: dict[str, Any] = _parse_yaml_frontmatter(fm_match.group(1)) if fm_match else {}
        body = text[fm_match.end() :] if fm_match else text

        m_num = _ADR_NUM_FILE_RE.match(md_path.name)
        if m_num:
            adr_id = _norm_adr_id(m_num.group(1), pad_width)
        elif str(fm.get("type", "")).lower() == "adr":
            adr_id = f"ADR-{md_path.stem}"
        else:
            continue

        title = str(fm.get("title") or "").strip()
        if not title:
            m_h1 = re.search(r"^#\s+(.+)$", body, re.MULTILINE)
            title = m_h1.group(1).strip() if m_h1 else md_path.stem

        date_val = str(fm.get("date") or "").strip()
        if re.fullmatch(r"\d{4}-\d{2}-\d{2}", date_val):
            decided_at = f"{date_val}T00:00:00Z"
        else:
            decided_at = date_val

        decisions_by_id[adr_id] = {
            "id": adr_id,
            "title": title,
            "decided_at": decided_at,
            "waives_findings": [],
            "supersedes": [],
        }
        decision_bodies[adr_id] = body

        # Frontmatter SUPERSEDES (this ADR supersedes target ADRs)
        fm_sup = fm.get("SUPERSEDES") or fm.get("supersedes") or []
        if isinstance(fm_sup, str):
            fm_sup = [fm_sup]
        for entry in fm_sup:
            if not entry or str(entry).strip().lower() in ("null", "none", "~"):
                continue
            for num in _WIKI_ADR_RE.findall(entry) + _ADR_REF_RE.findall(entry):
                target_id = _norm_adr_id(num, pad_width)
                if target_id != adr_id:
                    supersedes_pairs.append((adr_id, target_id))

        # Frontmatter SUPERSEDED_BY (reverse direction: newer ADR supersedes this ADR)
        fm_sup_by = fm.get("SUPERSEDED_BY") or fm.get("superseded_by") or []
        if isinstance(fm_sup_by, str):
            fm_sup_by = [fm_sup_by]
        for entry in fm_sup_by:
            if not entry or str(entry).strip().lower() in ("null", "none", "~"):
                continue
            for num in _WIKI_ADR_RE.findall(entry) + _ADR_REF_RE.findall(entry):
                newer_id = _norm_adr_id(num, pad_width)
                if newer_id != adr_id:
                    supersedes_pairs.append((newer_id, adr_id))

        # Body MADR/Nygard "Supersedes: ADR-XXXX"
        for m_sup in _BODY_SUPERSEDES_RE.finditer(body):
            for num in _ADR_REF_RE.findall(m_sup.group(1)):
                target_id = _norm_adr_id(num, pad_width)
                if target_id != adr_id:
                    supersedes_pairs.append((adr_id, target_id))

        # Body MADR/Nygard "Superseded by ADR-XXXX" (reverse direction!)
        status_line = str(fm.get("status_note") or "") + "\n" + body[:1500]
        for num in _BODY_SUPERSEDED_BY_RE.findall(status_line):
            newer_id = _norm_adr_id(num, pad_width)
            if newer_id != adr_id:
                supersedes_pairs.append((newer_id, adr_id))

    known_ids = set(decisions_by_id)
    for newer_id, older_id in sorted(set(supersedes_pairs)):
        if newer_id in known_ids and older_id in known_ids:
            sup_list = decisions_by_id[newer_id]["supersedes"]
            if older_id not in sup_list:
                sup_list.append(older_id)

    for adr_id, decision in decisions_by_id.items():
        older_ids = decision["supersedes"]
        decision["section_references"] = adr_section_references(
            decision_bodies[adr_id],
            fallback_adr=older_ids[0] if len(older_ids) == 1 else "",
            width=pad_width,
        )

    doc_claims: list[dict[str, Any]] = []
    if scan_docs and known_ids:
        adr_dir_set = {d.resolve() for d in search_dirs}
        candidate_docs: list[Path] = []
        docs_root = root / "docs"
        if docs_root.is_dir():
            for md in sorted(docs_root.rglob("*.md")):
                if any(parent in adr_dir_set for parent in md.parents):
                    continue
                candidate_docs.append(md)
        for top_md in sorted(root.glob("*.md")):
            candidate_docs.append(top_md)

        for doc_path in candidate_docs:
            rel_doc = str(doc_path.relative_to(root)).replace("\\", "/")
            text = doc_path.read_text(encoding="utf-8", errors="ignore")
            slug = re.sub(r"[^A-Za-z0-9]+", "-", rel_doc).strip("-").lower()
            for line_number, line_text in enumerate(text.splitlines(), start=1):
                referenced = sorted({
                    _norm_adr_id(num, pad_width)
                    for num in _ADR_REF_RE.findall(line_text)
                    if _norm_adr_id(num, pad_width) in known_ids
                })
                if not referenced:
                    continue
                doc_claims.append({
                    "id": f"DC-DOC-{slug}-L{line_number}",
                    "doc_path": rel_doc,
                    "claim_text": line_text,
                    "line_number": line_number,
                    "line_text": line_text,
                    "historical": is_historical_reference(rel_doc, line_text),
                    "section_references": adr_section_references(line_text, width=pad_width),
                    "verified_at": "",
                    "source_sha": "",
                    "targets": [],
                    "references_decisions": referenced,
                    "superseded_by": None,
                })

    decisions = [decisions_by_id[k] for k in sorted(decisions_by_id)]
    return {"decisions": decisions, "doc_claims": doc_claims}


def _map_sarif_severity(level: str, security_severity: float | None = None) -> str:
    if security_severity is not None:
        if security_severity >= 9.0:
            return "critical"
        if security_severity >= 7.0:
            return "high"
        if security_severity >= 4.0:
            return "medium"
        return "low"
    lv = level.strip().lower()
    if lv == "error":
        return "high"
    if lv == "warning":
        return "medium"
    return "low"


def _normalize_sarif_uri(uri: str, repo_root: Path | None) -> str:
    cleaned = uri.strip()
    if cleaned.startswith("file:///"):
        cleaned = cleaned[8:]
    elif cleaned.startswith("file://"):
        cleaned = cleaned[7:]
    cleaned = cleaned.replace("\\", "/")
    if cleaned.startswith("./"):
        cleaned = cleaned[2:]
    if repo_root is not None:
        try:
            p = Path(cleaned)
            if p.is_absolute():
                cleaned = str(p.resolve().relative_to(repo_root.resolve())).replace("\\", "/")
        except Exception:
            pass
    return cleaned


def load_sarif_findings(
    sarif_path: str | Path,
    *,
    repo_root: Path | None = None,
) -> list[dict[str, Any]]:
    """Parse a SARIF 2.1.0 JSON report into Release Check ``findings`` entries."""
    path = Path(sarif_path).resolve()
    if not path.is_file():
        raise FileNotFoundError(f"SARIF report not found: {path}")
    raw = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(raw, dict) or not isinstance(raw.get("runs"), list):
        raise ValueError(f"Invalid SARIF 2.1.0 JSON (missing 'runs' array): {path}")

    findings: list[dict[str, Any]] = []
    seen_ids: set[str] = set()
    for run in raw["runs"]:
        tool = (run.get("tool") or {}).get("driver") or {}
        tool_name = str(tool.get("name") or "sarif")
        rules_by_id: dict[str, dict[str, Any]] = {}
        for rule in tool.get("rules") or []:
            rid = str(rule.get("id") or "")
            if rid:
                rules_by_id[rid] = rule

        for result in run.get("results") or []:
            rule_id = str(result.get("ruleId") or "unknown-rule")
            rule_meta = rules_by_id.get(rule_id, {})
            level = str(
                result.get("level")
                or (rule_meta.get("defaultConfiguration") or {}).get("level")
                or "warning"
            )
            props = dict(rule_meta.get("properties") or {})
            props.update(result.get("properties") or {})
            sec_sev: float | None = None
            if "security-severity" in props:
                try:
                    sec_sev = float(props["security-severity"])
                except (TypeError, ValueError):
                    sec_sev = None
            severity = _map_sarif_severity(level, sec_sev)

            msg_obj = result.get("message") or {}
            title = str(msg_obj.get("text") or msg_obj.get("markdown") or rule_id).strip()

            locations = result.get("locations") or []
            if not locations:
                continue
            loc0 = locations[0] or {}
            phys = loc0.get("physicalLocation") or {}
            art_uri = str((phys.get("artifactLocation") or {}).get("uri") or "")
            if not art_uri:
                continue
            target_file = _normalize_sarif_uri(art_uri, repo_root)
            line_no = (phys.get("region") or {}).get("startLine") or 0

            logical = loc0.get("logicalLocations") or []
            target_symbol = str((logical[0] or {}).get("name") or "") or None if logical else None

            digest = hashlib.sha256(
                f"{tool_name}|{rule_id}|{target_file}|{line_no}|{title}".encode("utf-8")
            ).hexdigest()[:8]
            safe_rule = re.sub(r"[^A-Za-z0-9._-]+", "-", rule_id).strip("-") or "rule"
            fid = f"SARIF-{safe_rule}-{digest}"
            if fid in seen_ids:
                continue
            seen_ids.add(fid)

            findings.append(
                {
                    "id": fid,
                    "severity": severity,
                    "title": f"[{tool_name}/{rule_id}] {title}",
                    "target_file": target_file,
                    "target_symbol": target_symbol,
                }
            )
    return findings


def _infer_junit_covered_files(
    suite_el: ET.Element,
    *,
    repo_files: list[str],
    explicit_scope: str | None = None,
) -> list[str]:
    """Map a JUnit XML testsuite to repo files via explicit scope, file attrs, or stem match."""
    if explicit_scope:
        prefix = explicit_scope.replace("\\", "/").lstrip("./")
        return sorted(
            f for f in repo_files if f == prefix or f.startswith(prefix.rstrip("/") + "/")
        )

    covered: set[str] = set()
    test_stems: set[str] = set()
    repo_file_set = set(repo_files)

    for tc in suite_el.iter("testcase"):
        f_attr = str(tc.attrib.get("file") or "").replace("\\", "/").lstrip("./")
        if f_attr in repo_file_set:
            covered.add(f_attr)
        if f_attr:
            stem = Path(f_attr).stem
            if stem.startswith("test_"):
                test_stems.add(stem[5:].lower())
            elif stem.endswith("_test"):
                test_stems.add(stem[:-5].lower())
        classname = str(tc.attrib.get("classname") or "")
        for part in re.split(r"[./:\\]+", classname):
            low = part.lower()
            if low.startswith("test_") and len(low) > 5:
                test_stems.add(low[5:])
            elif low.endswith("_test") and len(low) > 5:
                test_stems.add(low[:-5])

    for rf in repo_files:
        p = Path(rf)
        stem = p.stem.lower()
        parts_low = {pt.lower() for pt in p.parts}
        if stem in test_stems:
            covered.add(rf)
            continue
        # Package-level match (e.g. test_release_check -> src/release_check/*.py)
        for ts in test_stems:
            if ts in parts_low and not rf.startswith(("tests/", "test/")):
                covered.add(rf)
                break

    return sorted(covered)


def load_junit_test_suites(
    junit_spec: str | Path,
    *,
    repo_files: Iterable[str] = (),
) -> list[dict[str, Any]]:
    """Parse a JUnit XML report into Release Check ``test_suites`` entries.

    Supports optional ``<path.xml>::<path_prefix>`` syntax to explicitly bind
    which directory or file prefix the JUnit suite covers (e.g.
    ``pytest.xml::src/neo4j``).
    """
    spec_str = str(junit_spec)
    explicit_scope: str | None = None
    if "::" in spec_str:
        path_part, explicit_scope = spec_str.split("::", 1)
    else:
        path_part = spec_str

    path = Path(path_part).resolve()
    if not path.is_file():
        raise FileNotFoundError(f"JUnit XML report not found: {path}")

    tree = ET.parse(path)
    root = tree.getroot()
    if root.tag == "testsuite":
        suite_els = [root]
    elif root.tag == "testsuites":
        suite_els = list(root.findall("testsuite"))
    else:
        raise ValueError(f"Unsupported JUnit XML root element <{root.tag}> in {path}")

    repo_file_list = sorted({f.replace("\\", "/") for f in repo_files})
    suites: list[dict[str, Any]] = []
    for idx, sel in enumerate(suite_els, start=1):
        raw_name = str(sel.attrib.get("name") or f"{path.stem}-{idx}").strip()
        failures = int(sel.attrib.get("failures") or 0)
        errors = int(sel.attrib.get("errors") or 0)
        skipped = int(sel.attrib.get("skipped") or 0)
        tests_count = int(sel.attrib.get("tests") or 0)

        tc_list = list(sel.iter("testcase"))
        if tests_count == 0 and tc_list:
            tests_count = len(tc_list)
        has_fail_el = any(
            tc.find("failure") is not None or tc.find("error") is not None
            for tc in tc_list
        )
        if failures > 0 or errors > 0 or has_fail_el:
            status = "failed"
        elif tests_count == 0 or (skipped >= tests_count and tests_count > 0):
            status = "skipped"
        else:
            status = "passed"

        safe_name = re.sub(r"[^A-Za-z0-9._-]+", "-", raw_name).strip("-") or f"suite-{idx}"
        ts_id = f"JUNIT-{safe_name}" if len(suite_els) == 1 else f"JUNIT-{safe_name}-{idx}"
        covers = _infer_junit_covered_files(
            sel,
            repo_files=repo_file_list,
            explicit_scope=explicit_scope,
        )
        suites.append(
            {
                "id": ts_id,
                "name": f"{raw_name} ({tests_count} tests, {failures + errors} failed)",
                "status": status,
                "covers": covers,
            }
        )
    return suites
