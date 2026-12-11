"""Проверка запуска Docker Compose и сохранности данных после перезапуска."""

import json
import os
import socket
import stat
import subprocess
import sys
from pathlib import Path
from secrets import token_urlsafe
from tempfile import TemporaryDirectory
from typing import Any
from uuid import uuid4

import httpx2

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from scripts.start_demo import DEMO_LOGINS, ensure_env, read_env


def require(condition: bool, message: str) -> None:
    if not condition:
        raise AssertionError(message)


def available_ports() -> tuple[int, int]:
    with socket.socket() as api, socket.socket() as web:
        api.bind(("127.0.0.1", 0))
        web.bind(("127.0.0.1", 0))
        return api.getsockname()[1], web.getsockname()[1]


def auth(client: httpx2.Client, username: str, password: str) -> tuple[str, dict[str, Any]]:
    response = client.post("/api/v1/auth/token", json={"username": username, "password": password})
    require(
        response.status_code == 200,
        f"Unexpected login status for {username}: {response.status_code}",
    )
    token = response.json()["access_token"]
    identity = client.get("/api/v1/auth/me", headers={"Authorization": f"Bearer {token}"})
    require(identity.status_code == 200, "The new token could not access the profile.")
    return token, identity.json()


def deployment(
    project: str, env_path: Path, api_port: int, web_port: int, settings: dict[str, str]
) -> None:
    prefix = ["docker", "compose", "--project-name", project, "--env-file", str(env_path)]
    # Запускаем временный проект без локальных переопределений Compose.
    environment = {
        key: value for key, value in os.environ.items() if not key.startswith("CARRENTAL_")
    }

    def run(
        *args: str, capture: bool = False, check: bool = True, timeout: int = 600
    ) -> subprocess.CompletedProcess[str]:
        return subprocess.run(
            [*prefix, *args],
            cwd=ROOT,
            env=environment,
            text=True,
            capture_output=capture,
            check=check,
            timeout=timeout,
        )

    def sql(statement: str) -> str:
        return run(
            "exec",
            "-T",
            "db",
            "psql",
            "-X",
            "-U",
            "carrental_owner",
            "-d",
            "carrental",
            "-v",
            "ON_ERROR_STOP=1",
            "-At",
            "-F",
            "|",
            "-c",
            statement,
            capture=True,
        ).stdout.strip()

    try:
        run("config", "--quiet")
        run("up", "--build", "--wait", "--wait-timeout", "180")
        status = run("ps", "--all", "--format", "json", capture=True).stdout
        entries = (
            json.loads(status)
            if status.lstrip().startswith("[")
            else [json.loads(line) for line in status.splitlines() if line.strip()]
        )
        services = {item["Service"]: item for item in entries}
        require(set(services) == {"db", "setup", "api", "frontend"}, "Unexpected Compose services.")
        require(services["setup"]["ExitCode"] == 0, "Setup did not exit successfully.")
        require(
            all(services[name]["Health"] == "healthy" for name in ("db", "api", "frontend")),
            "A service failed its health check.",
        )
        require(
            not any(port.get("PublishedPort") for port in services["db"].get("Publishers") or []),
            "The database must not publish a host port.",
        )
        require(
            sql("""
            SELECT (SELECT version_num FROM public.alembic_version),
                   (SELECT count(*) FROM public.bookings),
                   (SELECT count(*) FROM api_security.accounts),
                   has_table_privilege('carrental_app','public.bookings','INSERT'),
                   has_function_privilege('carrental_app',
                       'rental_ops.issue_rental(bigint,bigint,bigint,timestamp with time zone,integer,text)','EXECUTE')
        """)
            == "0009_acyclic_schema|480|3|f|t",
            "Unexpected schema, demo rows or grants.",
        )

        with httpx2.Client(
            base_url=f"http://127.0.0.1:{api_port}", timeout=10, trust_env=False
        ) as client:
            require(client.get("/health").json() == {"status": "ok"}, "FastAPI health failed.")
            require(
                client.get("/openapi.json").json()["info"]["title"] == "CarRental API",
                "Swagger API schema missing.",
            )
            for username, role in (
                ("demo_admin", "admin"),
                ("demo_manager", "manager"),
                ("demo_customer", "customer"),
            ):
                _, identity = auth(client, username, settings[DEMO_LOGINS[username]])
                require(identity["role"] == role, f"Unexpected role for {username}.")
            password = token_urlsafe(18)
            response = client.post(
                "/api/v1/auth/register",
                json={
                    "username": "persistence_check",
                    "password": password,
                    "full_name": "Persistence Check",
                    "email": "compose-check@example.com",
                },
            )
            require(response.status_code == 201, f"Registration failed: {response.status_code}")
            token, identity = auth(client, "persistence_check", password)
            saved_id = identity["customer_id"]

        web = f"http://127.0.0.1:{web_port}"
        require(
            httpx2.get(web, timeout=10, trust_env=False).status_code == 200,
            "Streamlit page unavailable.",
        )
        require(
            httpx2.get(web + "/_stcore/health", timeout=10, trust_env=False).status_code == 200,
            "Streamlit health failed.",
        )
        run("run", "--rm", "--no-deps", "setup", "python", "scripts/run_query.py", "--refresh")

        run("down")
        run("up", "--build", "--wait", "--wait-timeout", "180")
        with httpx2.Client(
            base_url=f"http://127.0.0.1:{api_port}", timeout=10, trust_env=False
        ) as client:
            user = client.get("/api/v1/auth/me", headers={"Authorization": f"Bearer {token}"})
            require(
                user.status_code == 200 and user.json()["customer_id"] == saved_id,
                "The new customer and token did not survive restart.",
            )
            auth(client, "demo_admin", settings[DEMO_LOGINS["demo_admin"]])
        require(
            sql(
                "SELECT (SELECT count(*) FROM public.bookings),(SELECT count(*) FROM api_security.accounts)"
            )
            == "480|4",
            "Restart duplicated demo rows or reset credentials.",
        )
        print(
            "Compose verified: bootstrap, health, restricted role, all three logins and persistent volume."
        )
    finally:
        run("down", "--volumes", "--remove-orphans", check=False, timeout=90)
        subprocess.run(
            ["docker", "image", "rm", f"{project}-app:local"],
            env=environment,
            check=False,
            capture_output=True,
            timeout=90,
        )


def main() -> None:
    api_port, web_port = available_ports()
    project = "carrentaltest_" + uuid4().hex[:8]
    with TemporaryDirectory(prefix="carrental-compose-") as directory:
        env_path = Path(directory) / ".env"
        ensure_env(env_path)
        original = env_path.read_bytes()
        ensure_env(env_path)
        require(env_path.read_bytes() == original, "A repeated setup rotated existing credentials.")
        require(
            stat.S_IMODE(env_path.stat().st_mode) == 0o600,
            "Unexpected permissions on demo secrets.",
        )
        with env_path.open("a", encoding="utf-8") as env:
            env.write(f"CARRENTAL_API_PORT={api_port}\nCARRENTAL_WEB_PORT={web_port}\n")
        deployment(project, env_path, api_port, web_port, read_env(env_path))


if __name__ == "__main__":
    main()
