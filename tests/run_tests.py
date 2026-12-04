#!/usr/bin/env python3
"""Unified MyAstro test runner: quick validation checks and full engine integration suite."""

from __future__ import annotations

import argparse
import json
import subprocess
import sys
import time
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
TESTS_DIR = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT))


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--full", action="store_true",
                        help="Also run slow full-engine numerical integration tests and engine/selftest.py")
    parser.add_argument("--pattern", default="test_*.py", help="unittest file glob pattern")
    parser.add_argument("-v", "--verbose", action="store_true")
    args = parser.parse_args(argv)

    import os
    os.environ["MYASTRO_FULL_TESTS"] = "1" if args.full else "0"

    start = time.perf_counter()
    loader = unittest.TestLoader()
    suite = loader.discover(str(TESTS_DIR), pattern=args.pattern)
    runner = unittest.TextTestRunner(verbosity=2 if args.verbose else 1)
    result = runner.run(suite)
    ok = result.wasSuccessful()

    selftest_ok = None
    if args.full and ok and args.pattern == "test_*.py":
        print("\nRunning installation smoke test (engine/selftest.py)...")
        proc = subprocess.run([sys.executable, str(ROOT / "engine" / "selftest.py")],
                              cwd=ROOT, text=True, capture_output=True)
        if proc.returncode != 0:
            print("SELFTEST FAILED:", file=sys.stderr)
            print(proc.stderr or proc.stdout, file=sys.stderr)
            ok = False
            selftest_ok = False
        else:
            selftest_ok = True
            info = json.loads(proc.stdout)
            print(f"Selftest OK (pyjhora={info.get('pyjhora')}, readings_guards={info.get('reading_guards')})")

    elapsed = round(time.perf_counter() - start, 2)
    summary = {
        "ok": ok,
        "mode": "full" if args.full else "fast",
        "tests_run": result.testsRun,
        "failures": len(result.failures),
        "errors": len(result.errors),
        "skipped": len(result.skipped),
        "selftest_ok": selftest_ok,
        "elapsed_seconds": elapsed,
    }
    print("\n" + json.dumps(summary))
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
