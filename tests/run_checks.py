"""Запуск интеграционных проверок CarRental во временных базах данных."""

import argparse
import os
import subprocess
import sys
from pathlib import Path
from time import monotonic

HERE = Path(__file__).resolve().parent
GROUPS = (
    ("Migrations and existing data", "check_migrations.py"),
    ("Database transactions", "check_transactions.py"),
    ("Batch loading", "check_seed_data.py"),
    ("SQL analytics", "check_analytics.py"),
    ("FastAPI and runtime privileges", "check_backend.py"),
    ("Streamlit demo", "check_frontend.py"),
)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--full",
        action="store_true",
        help="also run analytics against the full load profile on head",
    )
    args = parser.parse_args()
    failures = []
    for title, script in GROUPS:
        print(f"\n## {title}", flush=True)
        started = monotonic()
        options = ["--load"] if args.full and script == "check_analytics.py" else []
        result = subprocess.run(
            [sys.executable, str(HERE / script), *options],
            cwd=HERE.parent,
            env=dict(os.environ, PYTHONDONTWRITEBYTECODE="1"),
            check=False,
        )
        if result.returncode:
            failures.append(title)
        status = "passed" if result.returncode == 0 else "failed"
        print(f"{title}: {status} ({monotonic() - started:.1f} s)", flush=True)
    print(f"\nPassed {len(GROUPS) - len(failures)} of {len(GROUPS)} groups.", flush=True)
    return 1 if failures else 0


if __name__ == "__main__":
    raise SystemExit(main())
