"""Создание локальных секретов и запуск CarRental через Docker Compose."""

import argparse
import os
import subprocess
import sys
from pathlib import Path
from secrets import token_urlsafe

ROOT = Path(__file__).resolve().parents[1]
DEMO_LOGINS = {
    "demo_admin": "CARRENTAL_DEMO_ADMIN_PASSWORD",
    "demo_manager": "CARRENTAL_DEMO_MANAGER_PASSWORD",
    "demo_customer": "CARRENTAL_DEMO_CUSTOMER_PASSWORD",
}


def ensure_env(path: Path) -> None:
    settings = {
        "CARRENTAL_DB_OWNER_PASSWORD": token_urlsafe(32),
        "CARRENTAL_DB_APP_PASSWORD": token_urlsafe(32),
        "CARRENTAL_JWT_SECRET": token_urlsafe(48),
        **{name: token_urlsafe(18) for name in DEMO_LOGINS.values()},
        "CARRENTAL_SEED_DEMO": "true",
    }
    try:
        descriptor = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    except FileExistsError:
        return
    with os.fdopen(descriptor, "w", encoding="utf-8") as env:
        for key, value in settings.items():
            env.write(f"{key}={value}\n")


def read_env(path: Path) -> dict[str, str]:
    settings = {}
    if path.exists():
        for line in path.read_text(encoding="utf-8").splitlines():
            key, separator, value = line.partition("=")
            if separator and not key.lstrip().startswith("#"):
                settings[key.strip()] = value.strip().strip("\"'")
    return settings


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--credentials", action="store_true", help="display the local demo logins from .env"
    )
    args = parser.parse_args()
    env_file = ROOT / ".env"

    if args.credentials:
        settings = read_env(env_file) | dict(os.environ)
        if any(not settings.get(name) for name in DEMO_LOGINS.values()):
            parser.error("demo credentials have not been generated")
        for username, name in DEMO_LOGINS.items():
            print(f"{username}: {settings[name]}")
        return 0

    ensure_env(env_file)
    try:
        result = subprocess.run(
            ["docker", "compose", "up", "--build", "--wait", "--wait-timeout", "180"],
            cwd=ROOT,
            check=False,
        )
    except FileNotFoundError:
        print("Install Docker Engine with the Docker Compose plugin.", file=sys.stderr)
        return 1
    if result.returncode:
        return result.returncode

    settings = read_env(env_file) | dict(os.environ)
    print(f"Streamlit: http://127.0.0.1:{settings.get('CARRENTAL_WEB_PORT') or '8501'}")
    print(f"Swagger:   http://127.0.0.1:{settings.get('CARRENTAL_API_PORT') or '8000'}/docs")
    print("Demo logins: python scripts/start_demo.py --credentials")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
