import json
import os
import sys
from types import SimpleNamespace
from unittest.mock import patch

import pytest

from packages.behavioral_ai import demo
from packages.behavioral_ai.evaluation import final_report
from packages.behavioral_ai.evaluation.__main__ import main
from packages.behavioral_ai.evaluation.charts import render_charts
from packages.behavioral_ai.realtime.suspicious_activity import EvidencePolicy


def read(path):
    return json.loads(path.read_text(encoding="utf-8"))


def test_published_report_and_figures_match_aggregates():
    summary = read(demo.SUMMARY)
    config = demo.load_demo_config(summary)
    report = final_report.render_report(summary, config)
    assert report == (demo.ROOT / "docs/ai-evaluation-report.md").read_text(encoding="utf-8")
    assert "../config/behavioral-demo.json" in report
    assert "Development evidence only" in report
    assert "Short activity | N/A" in report
    for name, svg in render_charts(summary).items():
        assert f"results/ai/{name}" in report
        assert svg + "\n" == (demo.SUMMARY.parent / name).read_text(encoding="utf-8")


def test_demo_check_uses_desktop_and_backend_loaders(capsys):
    from apps.desktop.services.enrollment_worker import load_risk_threshold

    with patch.dict(os.environ, AI07_POLICY_MODE="legacy", BEHAVIORAL_CALIBRATION_REPORT="bad"):
        assert demo.main(["check"]) == 0
        config = read(demo.CONFIG)
        assert load_risk_threshold() == config["calibration"]["threshold"]
        assert EvidencePolicy.from_environment() == EvidencePolicy(**config["policy"])
        assert "Demo configuration OK" in capsys.readouterr().out


@pytest.mark.parametrize("action", ["backend", "desktop"])
def test_launch_commands_pass_the_same_frozen_settings(monkeypatch, action):
    launches = []

    def run(command, *, cwd):
        launches.append((command, cwd, dict(os.environ)))
        return SimpleNamespace(returncode=0)

    monkeypatch.setattr(demo.subprocess, "run", run)
    monkeypatch.setattr(demo.shutil, "which", lambda _: "npm")
    with patch.dict(os.environ, AI07_REQUIRED_WINDOWS="15", HEISENBERG_LOCAL_BACKEND_PORT="18047"):
        assert demo.main([action]) == 0
    (command, cwd, env), = launches
    assert env["HEISENBERG_PYTHON"] == sys.executable
    assert env["HEISENBERG_LOCAL_BACKEND_PORT"] == "8000"
    assert env["BEHAVIORAL_CALIBRATION_REPORT"] == str(demo.CONFIG)
    assert env["AI07_REQUIRED_WINDOWS"] == "3"
    assert env["AI07_WINDOW_SECONDS"] == "90"
    assert env["AI07_COOLDOWN_SECONDS"] == "30"
    assert env["AI07_POLICY_MODE"] == "multi-window"
    if action == "backend":
        assert command[-4:] == ["--host", "127.0.0.1", "--port", "8000"]
        assert cwd == demo.ROOT
    else:
        assert command == ["npm", "run", "desktop:start"]
        assert cwd == demo.ROOT / "apps/desktop/ui/app-ui-kit"


@pytest.mark.parametrize(("section", "key", "value"), [
    ("calibration", "threshold", 3.0),
    ("calibration", "threshold", True),
    ("policy", "required_windows", 4),
    ("protocol", "window_size", 50),
    ("protocol", "min_transition_coverage", 0.1),
    (None, "policy_mode", "legacy"),
    (None, "input_sha256", "different"),
])
def test_demo_drift_blocks_launch(monkeypatch, tmp_path, section, key, value):
    config = read(demo.CONFIG)
    target = config if section is None else config[section]
    target[key] = value
    path = tmp_path / "demo.json"
    path.write_text(json.dumps(config), encoding="utf-8")
    monkeypatch.setattr(demo, "CONFIG", path)
    monkeypatch.setattr(demo.subprocess, "run", lambda *a, **kw: pytest.fail("launched"))
    with pytest.raises(SystemExit) as exc:
        demo.main(["backend"])
    assert exc.value.code == 2


def test_report_refuses_playback_and_private_paths(tmp_path):
    for args in (["--synthetic"], ["--keyrecs", "test.csv", "--output", str(tmp_path / "p.json")]):
        with pytest.raises(SystemExit) as exc:
            main([*args, "--report"])
        assert exc.value.code == 2


def test_report_command_rebuilds_and_rejects_changed_dataset(tmp_path, monkeypatch):
    # Use a temporary calibration for a local CSV fixture, never the demo files.
    csv = tmp_path / "test.csv"
    with csv.open("w", encoding="utf-8") as file:
        file.write("participant,session,key1,key2,DU.key1.key1,DD.key1.key2,DU.key1.key2,UD.key1.key2\n")
        for user in range(1, 11):
            for session in (1, 2):
                file.write(f"p{user:03},{session},a,a,0.08,0.15,0.23,0.07\n" * 300)
    args = ["--keyrecs", str(csv)]
    assert main([*args, "--figures", str(tmp_path / "reference")]) == 0
    ref = read(tmp_path / "reference/summary.json")
    config = read(demo.CONFIG)
    config["input_sha256"] = ref["input_sha256"]
    config["calibration"]["threshold"] = ref["calibration"]["threshold"]
    path = tmp_path / "temporary.json"
    path.write_text(json.dumps(config), encoding="utf-8")
    monkeypatch.setattr(demo, "CONFIG", path)
    monkeypatch.setattr(final_report, "ROOT", tmp_path)

    def outputs():
        return {p.name: p.read_bytes() for p in (tmp_path / "docs").rglob("*") if p.is_file()}

    assert main([*args, "--report"]) == 0
    files = outputs()
    assert len(files) == 7 and "ai-evaluation-report.md" in files
    assert read(tmp_path / "docs/results/ai/summary.json") == ref
    assert main([*args, "--report"]) == 0
    assert outputs() == files
    with csv.open("a", encoding="utf-8") as file:
        file.write("p010,2,a,a,0.08,0.15,0.23,0.07\n")
    with pytest.raises(SystemExit) as exc:
        main([*args, "--report"])
    assert exc.value.code == 2
    assert outputs() == files
