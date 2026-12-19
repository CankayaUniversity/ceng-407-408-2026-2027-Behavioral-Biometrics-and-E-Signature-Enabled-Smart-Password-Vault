import json
from xml.etree import ElementTree

import pytest

from packages.behavioral_ai.evaluation.__main__ import main
from packages.behavioral_ai.evaluation.charts import render_charts
from packages.behavioral_ai.evaluation.experiment import run_experiment
from packages.behavioral_ai.evaluation.figures import plot_data
from packages.behavioral_ai.evaluation.inputs import synthetic_inputs
from packages.behavioral_ai.evaluation.reporting import build_report
from packages.behavioral_ai.evaluation.variations import analyze_variations


@pytest.fixture
def inputs():
    sessions, split = synthetic_inputs()
    result = run_experiment(sessions, split)
    report = build_report(result, sessions, source="synthetic-playback-v1")
    report["variations"] = analyze_variations(sessions, result)
    return result, report


def test_cli_generates_all_files_and_is_repeatable(tmp_path):
    directory = tmp_path / "ai"
    args = ["--synthetic", "--figures", str(directory)]
    assert main(args) == 0
    first = {p.name: p.read_bytes() for p in directory.iterdir()}
    assert set(first) == {
        "roc.svg", "threshold-sweep.svg", "score-distributions.svg",
        "false-alarms.svg", "detection-latency.svg", "summary.json",
    }
    for name, content in first.items():
        if name.endswith(".svg"):
            root = ElementTree.fromstring(content)
            assert root.tag == "{http://www.w3.org/2000/svg}svg"
            labels = " ".join(root.itertext())
            assert "synthetic-playback-v1" in labels
            assert "TEST SPLIT" in labels and "Threshold" in labels
    assert main(args) == 0
    assert first == {p.name: p.read_bytes() for p in directory.iterdir()}


def test_no_private_report_fields_in_exports(inputs):
    result, report = inputs
    report["keyrecs_quality"] = {
        "input_recordings": 11, "rejected_rows": 2,
        "excluded_recordings": {"private-sid": {"sample_count": 1}},
    }
    data = plot_data(result, report)
    assert data["keyrecs"]["excluded_recordings"] == 1
    exported = json.dumps([data, render_charts(data)], allow_nan=False)
    for private in ("private-sid", "playback-0", "source_user_id", "claimed_user_id",
                    "session_content_sha256", "enrolled_user_ids", "test_trials",
                    "development_trials", "unknown-test", "dwell_ms", "flight_ms"):
        assert private not in exported
    assert len(data["input_sha256"]) == 64


def test_sweep_and_histogram_match_ai08(inputs):
    result, report = inputs
    data = plot_data(result, report)
    metrics = result.test_metrics
    selected, = [r for r in data["sweep"] if r["distance"] == metrics.threshold]
    assert selected["far"] == metrics.false_acceptance_rate
    assert selected["frr"] == metrics.false_rejection_rate
    assert sum(data["histogram"]["genuine"]) == metrics.genuine_trials
    assert sum(data["histogram"]["impostor"]) == metrics.impostor_trials
    assert data["roc_far_tar"][0] == [0, 0]
    assert data["roc_far_tar"][-1] == [1, 1]
    assert all(a <= c and b <= d for (a, b), (c, d) in
               zip(data["roc_far_tar"], data["roc_far_tar"][1:]))


def test_missing_observations_display_as_undefined(inputs):
    data = plot_data(*inputs)
    charts = render_charts(data)
    assert "N/A" in charts["false-alarms.svg"]
    assert "No detections" in charts["detection-latency.svg"]
    assert data["variations"]["conditions"]["short_activity"]["window_frr"] is None


def test_mismatched_threshold_rejected(inputs):
    result, report = inputs
    report["variations"]["threshold"] = -1
    with pytest.raises(ValueError, match="threshold"):
        plot_data(result, report)


def test_private_output_cannot_be_written_into_figures(tmp_path):
    with pytest.raises(SystemExit) as exc:
        main(["--synthetic", "--figures", str(tmp_path),
              "--output", str(tmp_path / "private.json")])
    assert exc.value.code == 2
    assert not list(tmp_path.iterdir())


def test_ties_zero_threshold_and_detection_spread(tmp_path):
    csv = tmp_path / "free-text.csv"
    with csv.open("w", encoding="utf-8") as file:
        file.write("participant,session,key1,key2,DU.key1.key1,DD.key1.key2,DU.key1.key2,UD.key1.key2\n")
        for user in range(1, 11):
            for session in (1, 2):
                dd = 0.15 if user % 5 else 0.25
                file.write(f"p{user:03},{session},a,a,0.08,{dd},{dd+0.08},{dd-0.08}\n" * 300)
    directory = tmp_path / "ai"
    assert main(["--keyrecs", str(csv), "--figures", str(directory)]) == 0
    data = json.loads((directory / "summary.json").read_text(encoding="utf-8"))
    assert data["test_metrics"]["threshold"] == 0
    assert data["sweep"][0]["frr"] == 0
    assert data["sweep"][0]["far"] == pytest.approx(84 / (84 + 48))
    assert data["variations"]["takeover"]["unknown"]["middle_half_seconds"] == [74.75, 74.75]
    assert "74.75" in (directory / "detection-latency.svg").read_text(encoding="utf-8")
    assert "p004" not in (directory / "summary.json").read_text(encoding="utf-8")
