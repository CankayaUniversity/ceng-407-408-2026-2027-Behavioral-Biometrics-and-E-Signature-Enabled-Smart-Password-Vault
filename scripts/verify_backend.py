"""Run from the repository root on POSIX after installing test dependencies."""

import os
import socket
import subprocess
import sys
from pathlib import Path
from tempfile import TemporaryDirectory

import httpx


def main():
    with TemporaryDirectory(prefix="heisenberg-backend-") as directory:
        env = dict(
            os.environ,
            DATABASE_URL=f"sqlite:///{directory}/test.db",
            AI07_POLICY_MODE="legacy",
            PYTHON_DOTENV_DISABLED="1",
        )
        python = [sys.executable, "-m"]
        subprocess.run(
            [*python, "services.backend.app.database.init_db"], env=env, check=True
        )
        # Queue the health request on the same socket Uvicorn inherits. No port race.
        with socket.socket() as sock:
            sock.bind(("127.0.0.1", 0))
            sock.listen()
            port = sock.getsockname()[1]
            with subprocess.Popen(
                [
                    *python,
                    "uvicorn",
                    "services.backend.app.main:app",
                    "--fd",
                    str(sock.fileno()),
                ],
                env=env,
                pass_fds=(sock.fileno(),),
            ) as server:
                try:
                    response = httpx.get(
                        f"http://127.0.0.1:{port}/health", trust_env=False, timeout=15
                    )
                    if response.status_code != 200 or response.json() != {
                        "database": "ok",
                        "status": "ok",
                    }:
                        raise RuntimeError("Fresh database health check failed")
                finally:
                    server.terminate()
                    try:
                        server.wait(timeout=5)
                    except subprocess.TimeoutExpired:
                        server.kill()
        integration = """backend_health backend_workflow database_models device_pairing
            behavioral_risk_api attention_mode_api step_up_api linked_devices vault_sync
            device_acceptance desktop_login desktop_enrollment live_behavior
            security/test_vault_backend_authority_integration"""
        unit = """auth_examples auth_openapi auth_schemas device_protocol device_signing
            fingerprint_model mock_device reauthentication desktop_session"""
        files = [
            Path("tests/integration") / (name if "/" in name else f"test_{name}")
            for name in integration.split()
        ]
        files.extend(Path("tests/unit") / f"test_{name}" for name in unit.split())
        files.append(Path("tests/unit/security/test_session_authority"))
        return subprocess.call(
            [
                *python,
                "pytest",
                "-q",
                "-ra",
                "--basetemp",
                f"{directory}/pytest",
                *(str(path.with_suffix(".py")) for path in files),
            ],
            env=env,
        )


if __name__ == "__main__":
    sys.exit(main())
