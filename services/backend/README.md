# Heisenberg Vault backend

Run from the repository root. The project requires Python 3.11+. These commands
were checked on macOS arm64 with Python 3.12 and Node 24. Node 22+ enables the
WebCrypto interoperability test. Without it pytest reports a skip. SQLite ships
with the tested Python build. No external database, desktop, sensor or model
server is required.

## Install

```sh
python3.12 -m venv .venv
source .venv/bin/activate
python -m pip install -r services/backend/requirements.txt 'cryptography>=50' argon2-cffi httpx pytest PyYAML
```

## Verify a fresh backend

```sh
python scripts/verify_backend.py
```

The runner overrides DATABASE_URL, disables dotenv loading, initializes a new
temporary SQLite file and starts Uvicorn on an OS-assigned loopback port. It
checks GET /health and stops the child before running the API, device, policy,
session authority and contract suites through pytest. The integration fixtures
use their own SQLite files and FastAPI TestClient. The runner removes its
temporary directory on exit. Its inherited socket requires POSIX file descriptor
support. Allow localhost binding when running in a sandbox.

Expect `Database tables created.`, HTTP 200 for health, server shutdown and
a pytest summary. The [recorded run](../../docs/backend-test-report.md) had
342 passes and one deprecation warning. A failed startup or test returns a
nonzero exit status.

To run only the two signed workflows, or the wider integration selection
without starting a listener, use the following commands in a fresh shell
with the environment activated and the default legacy policy.

```sh
python -m pytest -q tests/integration/test_backend_workflow.py::test_signed_recovery
python -m pytest -q tests/integration/test_backend_workflow.py tests/integration/test_device_pairing.py tests/integration/test_behavioral_risk_api.py tests/integration/test_device_acceptance.py
```

## Run a local development server

Use a new database path for development. The default is `sqlite:///./backend.db`.
A root .env is optional. Exported values override it. Keep databases, .env,
pairing codes and bearer tokens out of source control.

```sh
export DATABASE_URL=sqlite:///./heisenberg-local.db
python -m services.backend.app.database.init_db
python -m uvicorn services.backend.app.main:app --host 127.0.0.1 --port 8000
```

Initialization creates missing tables and adds a few legacy challenge and
session columns. It is not a general migration system. Back up existing data
before using an older schema. SQLite foreign keys are enabled on application
connections. Use the same directory and URL for initialization and serving.

Check <http://127.0.0.1:8000/health> for `{"status":"ok","database":"ok"}`.
Startup checks connectivity. Health returns 503 if the database subsequently
becomes unavailable. If port 8000 is occupied, use `--port 8001` and update
the client URL. For missing tables check DATABASE_URL and run initialization
before startup. Stop the server with Ctrl-C.

## Authentication and policy

See [the HTTP contract](../../contracts/auth.openapi.yaml) for request bodies,
conditional bearer requirements and error responses. FastAPI also serves
/docs and /redoc. Register a synthetic display name, pair with the single-use
code and device public key, then sign a fresh login challenge. Keep signing
keys on the device. Use the returned session token for status, risk and logout.
The server never needs a Vault passphrase or biometric sample.

The default AI07_POLICY_MODE is legacy. One fresh elevated scored window
restricts a trusted session. Set AI07_POLICY_MODE=multi-window before startup
to use sustained evidence (AI07_REQUIRED_WINDOWS=3, AI07_WINDOW_SECONDS=90,
AI07_COOLDOWN_SECONDS=30 by default). Optional scoped-input attention can
trigger on one elevated scored window subject to cooldown. See the
[risk contract](../../contracts/behavioral_risk_api.md). Step-up can also
request a fresh fingerprint. Signed recovery requires the original bearer and
device, preserves expiry and leaves local Vault unlocking to the desktop.
