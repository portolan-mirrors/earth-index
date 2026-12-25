#!/usr/bin/env python3
"""Run every SQL and Python fence in the published docs; fail on an error or
an empty result. Also run every claim check: an HTML comment holding a query
that returns the rows contradicting the claim next to it. A claim check that
returns rows fails.

The docs under catalog/ are the only copy of the queries: this reads them
from the Markdown. SQL runs in DuckDB (with httpfs and spatial), Python in a
subprocess with this interpreter. A fence preceded by ``<!-- no-rows -->``
may return no rows.

    python tests/test_doc_queries.py                     # the published URLs
    DOCS_BASE=catalog python tests/test_doc_queries.py   # the local tree
"""
import os
import re
import subprocess
import sys
from pathlib import Path

import duckdb

ROOT = Path(__file__).resolve().parent.parent
CATALOG = ROOT / "catalog"
sys.path.insert(0, str(ROOT / "tools"))
from build_catalog import PUBLIC, S3  # noqa: E402

LOCAL = os.environ.get("DOCS_BASE")
FENCE = re.compile(r"(<!-- no-rows -->\s*)?```(sql|python)\n(.*?)```", re.S)
CLAIM = re.compile(r"<!--\s*claim check:(.*?)-->", re.S)


def docs() -> list[Path]:
    return sorted(CATALOG.rglob("README.md")) + sorted(CATALOG.rglob("AGENTS.md"))


def localize(code: str, lang: str) -> str:
    """Point this catalog's published URLs at the local tree. Earth Genome's
    files are always read where they are."""
    if not LOCAL:
        return code
    local = str((ROOT / LOCAL).resolve())
    code = code.replace(S3, local)
    return code.replace(PUBLIC, local if lang == "sql" else f"file://{local}")


def run_sql(code: str) -> list:
    con = duckdb.connect()
    con.sql("INSTALL httpfs; LOAD httpfs; INSTALL spatial; LOAD spatial;")
    statements = [s.strip() for s in code.split(";") if s.strip()
                  and not all(line.strip().startswith("--") for line in s.strip().splitlines())]
    result = []
    for stmt in statements:
        rel = con.sql(stmt)
        if rel is not None:
            result = rel.fetchall()
            print("    " + repr(result[:3])[:300])
    return result


def run_python(code: str) -> int:
    # A reader's AWS setup must not matter: the recipes read public files.
    env = dict(os.environ, AWS_PROFILE="no-such-profile", AWS_CONFIG_FILE=os.devnull,
               AWS_SHARED_CREDENTIALS_FILE=os.devnull)
    for key in ("AWS_ACCESS_KEY_ID", "AWS_SECRET_ACCESS_KEY", "AWS_SESSION_TOKEN"):
        env.pop(key, None)
    proc = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, env=env,
                          timeout=900)
    if proc.returncode != 0:
        raise RuntimeError(proc.stderr.strip().splitlines()[-1] if proc.stderr else "failed")
    print("    " + proc.stdout.strip()[:300])
    return len(proc.stdout.strip().splitlines())


def line_of(text: str, pos: int) -> int:
    return text[:pos].count("\n") + 1


failures, ran = [], 0
for path in docs():
    text = path.read_text()
    for m in FENCE.finditer(text):
        allow_empty, lang, code = bool(m.group(1)), m.group(2), localize(m.group(3), m.group(2))
        where = f"{path.relative_to(ROOT)} ({lang}, line {line_of(text, m.start())})"
        print(f"run {where}", flush=True)
        ran += 1
        try:
            rows = len(run_sql(code)) if lang == "sql" else run_python(code)
        except Exception as exc:  # noqa: BLE001 - report every failing fence
            failures.append(f"{where}: {exc}")
            continue
        if rows == 0 and not allow_empty:
            failures.append(f"{where}: returned no rows")
    for m in CLAIM.finditer(text):
        where = f"{path.relative_to(ROOT)} (claim check, line {line_of(text, m.start())})"
        print(f"run {where}", flush=True)
        ran += 1
        try:
            rows = run_sql(localize(m.group(1), "sql"))
        except Exception as exc:  # noqa: BLE001
            failures.append(f"{where}: {exc}")
            continue
        if rows:
            failures.append(f"{where}: {len(rows)} row(s) contradict the claim")

print(f"\n{ran} fence(s) and claim check(s) run")
if ran == 0:
    failures.append("no SQL or Python fence found under catalog/")
if failures:
    print("\n".join(f"FAIL {f}" for f in failures))
    sys.exit(1)
print("every documented query ran")
