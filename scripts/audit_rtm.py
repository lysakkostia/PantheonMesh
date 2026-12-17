"""PantheonMesh — Automated Requirements Traceability Matrix (RTM) Auditor."""

from __future__ import annotations

import re
import sys
from pathlib import Path

ROOT_DIR = Path(__file__).resolve().parent.parent
REQ_PATTERN = re.compile(r"REQ-(?:FR|NFR)-\d{2}")
PATH_REF_PATTERN = re.compile(r"(?:pantheonmesh|tests|docs|scripts|spec)/[A-Za-z0-9_./-]+\.(?:py|md)")
ROOT_DOC_PATTERN = re.compile(r"\bREADME(?:\.uk)?\.md\b")
ALLOWED_STATUSES = ("VERIFIED (PASS)", "PLANNED")


def run_rtm_audit() -> tuple[bool, dict[str, int], list[str]]:
    """Audit spec/traceability_matrix.md bidirectionally against spec/srs.md and disk files."""
    errors: list[str] = []
    srs_text = (ROOT_DIR / "spec" / "srs.md").read_text(encoding="utf-8")
    rtm_text = (ROOT_DIR / "spec" / "traceability_matrix.md").read_text(encoding="utf-8")

    srs_reqs = sorted(set(REQ_PATTERN.findall(srs_text)))
    rtm_reqs = sorted(set(REQ_PATTERN.findall(rtm_text)))

    for req in srs_reqs:
        if req not in rtm_reqs:
            errors.append(f"SRS requirement {req} is missing from spec/traceability_matrix.md.")

    for req in rtm_reqs:
        if req not in srs_reqs:
            errors.append(f"RTM references unknown requirement ID {req} absent from spec/srs.md.")

    table_rows = [
        line
        for line in rtm_text.splitlines()
        if line.startswith("|")
        and not line.startswith("|---")
        and "Business Goal / Need" not in line
    ]

    for row in table_rows:
        cells = [c.strip() for c in row.split("|")[1:-1]]
        if len(cells) < 9:
            errors.append(f"Malformed RTM row (< 9 columns): {row[:80]}")
            continue
        for idx, cell in enumerate(cells, start=1):
            if not cell:
                errors.append(f"Empty cell at column {idx} in RTM row: {row[:80]}")
        status_cell = cells[-1]
        if not any(status in status_cell for status in ALLOWED_STATUSES):
            errors.append(f"Invalid RTM status {status_cell!r} in row: {row[:80]}")

    test_files = sorted((ROOT_DIR / "tests").glob("test_*.py"))
    for tf in test_files:
        rel_test = tf.relative_to(ROOT_DIR).as_posix()
        if rel_test not in rtm_text:
            errors.append(f"Test suite {rel_test} is not referenced in spec/traceability_matrix.md.")

    cited_paths = sorted(set(PATH_REF_PATTERN.findall(rtm_text)))
    for ref in cited_paths:
        if not (ROOT_DIR / ref).exists():
            errors.append(f"RTM references non-existent path: {ref}")

    root_docs = sorted(set(ROOT_DOC_PATTERN.findall(rtm_text)))
    for doc_name in root_docs:
        if not (ROOT_DIR / doc_name).exists():
            errors.append(f"RTM references missing root doc: {doc_name}")

    summary = {
        "srs_requirements": len(srs_reqs),
        "rtm_requirements": len(rtm_reqs),
        "rows_checked": len(table_rows),
        "test_suites": len(test_files),
        "paths_checked": len(cited_paths) + len(root_docs),
    }
    return len(errors) == 0, summary, errors


def main() -> int:
    passed, summary, errors = run_rtm_audit()
    print("=== PantheonMesh Automated RTM Audit ===")
    print(
        f"SRS Requirements: {summary['srs_requirements']} | RTM Mapped: {summary['rtm_requirements']} | "
        f"Rows: {summary['rows_checked']} | Test Suites: {summary['test_suites']} | "
        f"Path Refs: {summary['paths_checked']}"
    )
    for err in errors:
        print(f"ERROR: {err}", file=sys.stderr)
    if not passed:
        print(f"RTM Audit FAILED ({len(errors)} errors).", file=sys.stderr)
        return 1
    print("RTM Audit PASSED: 0 empty cells, 0 unknown IDs, 0 orphaned tests, 0 broken paths.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
