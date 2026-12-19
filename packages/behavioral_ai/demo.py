"""Opt-in SEC08-03 demo launcher. Ordinary application startup stays unchanged."""

import argparse
import json
import math
import os
import shutil
import subprocess
import sys
from pathlib import Path

from .features.config import FEATURE_VERSION, MIN_TRANSITION_COVERAGE, WINDOW_SIZE
from .realtime.suspicious_activity import EvidencePolicy


ROOT = Path(__file__).resolve().parents[2]
CONFIG = ROOT / "config/behavioral-demo.json"
SUMMARY = ROOT / "docs/results/ai/summary.json"


def load_demo_config(summary):
    """Reject incompatible demo settings and drift from the evaluated candidate."""
    config = json.loads(CONFIG.read_text(encoding="utf-8"))
    policy = config["policy"]
    threshold = config["calibration"]["threshold"]
    protocol = {
        "window_size": WINDOW_SIZE,
        "min_transition_coverage": MIN_TRANSITION_COVERAGE,
        "acceptance_rule": "distance <= threshold",
    }
    variations = summary["variations"]
    if not (
        type(config["report_version"]) is int and config["report_version"] == 1
        and config["scope"] == "development-demo-only"
        and config["data_source"] == summary["source"] == "keyrecs-free-v2"
        and config["input_sha256"] == summary["input_sha256"]
        and config["feature_version"] == summary["feature_version"] == FEATURE_VERSION
        and config["model"]["name"] == summary["model"] == "standardized-rms-baseline-v1"
        and config["protocol"] == protocol
        and all(summary["protocol"][key] == value for key, value in protocol.items())
        and type(threshold) in (float, int) and math.isfinite(threshold) and threshold >= 0
        and threshold == summary["calibration"]["threshold"]
        == summary["test_metrics"]["threshold"] == variations["threshold"]
        and config["policy_mode"] == "multi-window"
        and policy == variations["policy"]
    ):
        raise ValueError("Demo settings or evaluation inputs differ from the frozen candidate.")
    EvidencePolicy(**policy)
    return config


def configure_demo(config):
    """Set process-local values before either child reads its environment."""
    from apps.desktop.services.enrollment_worker import load_risk_threshold

    policy = config["policy"]
    os.environ.update({
        "BEHAVIORAL_CALIBRATION_REPORT": str(CONFIG),
        "AI07_POLICY_MODE": config["policy_mode"],
        "AI07_REQUIRED_WINDOWS": str(policy["required_windows"]),
        "AI07_WINDOW_SECONDS": str(policy["window_seconds"]),
        "AI07_COOLDOWN_SECONDS": str(policy["cooldown_seconds"]),
        "HEISENBERG_PYTHON": sys.executable,
        "HEISENBERG_LOCAL_BACKEND_PORT": "8000",
    })
    if load_risk_threshold() != config["calibration"]["threshold"]:
        raise ValueError("Desktop rejected the demo calibration.")
    if EvidencePolicy.from_environment() != EvidencePolicy(**policy):
        raise ValueError("AI-07 settings differ from the demo configuration.")


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("check", "backend", "desktop"))
    args = parser.parse_args(argv)
    try:
        summary = json.loads(SUMMARY.read_text(encoding="utf-8"))
        config = load_demo_config(summary)
        configure_demo(config)
        print(f"Demo configuration OK: {CONFIG}", flush=True)
        print(f"Threshold {config['calibration']['threshold']} | "
              f"{config['policy_mode']} {config['policy']}", flush=True)
        if args.action == "check":
            return 0
        if args.action == "backend":
            command = [sys.executable, "-m", "uvicorn", "services.backend.app.main:app",
                       "--host", "127.0.0.1", "--port", os.environ["HEISENBERG_LOCAL_BACKEND_PORT"]]
            cwd = ROOT
        else:
            npm = shutil.which("npm.cmd" if os.name == "nt" else "npm")
            if not npm:
                raise ValueError("npm is required to start the desktop.")
            command = [npm, "run", "desktop:start"]
            cwd = ROOT / "apps/desktop/ui/app-ui-kit"
        return subprocess.run(command, cwd=cwd).returncode
    except (OSError, KeyError, TypeError, ValueError, OverflowError) as error:
        parser.exit(2, f"Demo startup stopped: {error}\n")


if __name__ == "__main__":
    raise SystemExit(main())
