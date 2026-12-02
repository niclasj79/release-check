"""Release Check — graph-native release readiness built on Relate by Neo4j."""
from __future__ import annotations

__version__ = "0.1.0"

from release_check.analyze import DIFF_SCHEMA, EXPLAIN_SCHEMA, diff_releases, explain_entity
from release_check.graph import (
    Edge,
    Node,
    RelateGraphStore,
    ReleaseGraph,
    extract_minimal_proof_graph,
)
from release_check.importers import (
    discover_markdown_adrs_and_docs,
    load_junit_test_suites,
    load_sarif_findings,
)
from release_check.receipt import (
    ATTESTATION_VERSION,
    sign_verdict_receipt,
    verify_verdict_receipt,
)
from release_check.scanner import scan_git_repository, scan_release_directory
from release_check.simulate import WHAT_IF_SCHEMA, simulate_what_if
from release_check.verdict import evaluate_relate_database, evaluate_release

__all__ = [
    "__version__",
    "ATTESTATION_VERSION",
    "DIFF_SCHEMA",
    "EXPLAIN_SCHEMA",
    "WHAT_IF_SCHEMA",
    "Edge",
    "Node",
    "RelateGraphStore",
    "ReleaseGraph",
    "diff_releases",
    "discover_markdown_adrs_and_docs",
    "evaluate_relate_database",
    "evaluate_release",
    "explain_entity",
    "extract_minimal_proof_graph",
    "load_junit_test_suites",
    "load_sarif_findings",
    "scan_git_repository",
    "scan_release_directory",
    "sign_verdict_receipt",
    "simulate_what_if",
    "verify_verdict_receipt",
]
