import json

import pytest

from packages.behavioral_ai.evaluation.__main__ import main
from packages.behavioral_ai.evaluation.experiment import run_experiment
from packages.behavioral_ai.evaluation.inputs import keyrecs_split, synthetic_inputs
from packages.behavioral_ai.evaluation.metrics import (
    equal_error_rate,
    error_curve,
    summarize_trials,
)
from packages.behavioral_ai.evaluation.reporting import metrics_dict
from packages.behavioral_ai.evaluation.scoring import VerificationTrial


def trial(distance, user):
    return VerificationTrial("a", user, "session", 0, distance, user != "unknown")


def test_confusion_counts_and_disjoint_far_denominators():
    trials = [
        trial(1, "a"), trial(3, "a"), trial(1, "b"),
        trial(2, "unknown"), trial(3, "unknown"), trial(4, "unknown"),
    ]
    metrics = metrics_dict(summarize_trials(trials, threshold=2))
    assert metrics["true_acceptances"] == metrics["false_rejections"] == 1
    assert metrics["true_rejections"] == metrics["false_acceptances"] == 2
    assert metrics["false_acceptance_rate"] == 0.5
    assert metrics["enrolled_impostor_trials"] == 1
    assert metrics["enrolled_false_acceptance_rate"] == 1.0
    assert metrics["unknown_false_acceptance_rate"] == pytest.approx(1 / 3)


def test_missing_subgroups_are_undefined():
    for user, absent in [("unknown", "enrolled"), ("b", "unknown")]:
        metrics = metrics_dict(summarize_trials([trial(2, user)], threshold=1))
        assert metrics[f"{absent}_false_acceptance_rate"] is None


@pytest.mark.parametrize(("trials", "expected"), [
    ([], None),
    ([trial(1, "a")], None),
    ([trial(1, "unknown")], None),
    ([trial(1, "a"), trial(2, "b")], 0),
    ([trial(2, "a"), trial(1, "b")], 1),
    ([trial(0, "a"), trial(0, "b")], 0.5),
    ([trial(0, "a"), trial(1, "a"), trial(1, "b")], 1 / 3),
])
def test_eer_interpolates_tied_scores_independently_of_order(trials, expected):
    for ordered in (trials, reversed(trials)):
        value = equal_error_rate(ordered)
        if expected is None:
            assert value is None
        else:
            assert value == pytest.approx(expected)


def test_threshold_sweep_agrees_with_fixed_decisions():
    trials = [trial(0, "a"), trial(1, "a"), trial(1, "b"), trial(3, "unknown")]
    curve = list(error_curve(trials))
    assert curve[0] == (None, 0.0, 1.0)
    assert [row[0] for row in curve[1:]] == [0, 1, 3]
    for threshold, far, frr in curve[1:]:
        metrics = summarize_trials(trials, threshold=threshold)
        assert (far, frr) == (metrics.false_acceptance_rate, metrics.false_rejection_rate)


def test_changing_test_windows_never_changes_calibration():
    sessions, split = synthetic_inputs()
    before = run_experiment(sessions, split)
    for sid in split.test_ids:
        for sample in sessions[sid]["samples"]:
            sample["dwell_ms"] += 100
    after = run_experiment(sessions, split)
    assert after.calibration == before.calibration
    assert after.test_metrics.threshold == before.calibration.threshold
    assert after.test_metrics.false_rejections > before.test_metrics.false_rejections


def test_synthetic_cli_preserves_determinism_and_times_once_per_window(tmp_path, capsys):
    first, second = tmp_path / "a.json", tmp_path / "b.json"
    assert main(["--synthetic", "--output", str(first), "--latency"]) == 0
    assert "Verification latency (3 windows)" in capsys.readouterr().out
    assert main(["--synthetic", "--output", str(second)]) == 0
    assert first.read_bytes() == second.read_bytes()
    report = json.loads(first.read_text(encoding="utf-8"))
    assert report["data_source"] == "synthetic-playback-v1"
    assert report["protocol"]["window_size"] == 100
    assert report["protocol"]["min_transition_coverage"] == 0.7
    assert len(report["session_content_sha256"]) == 10
    assert report["test_metrics"]["equal_error_rate"] is not None
    assert "samples" not in report
    assert "latency" not in report


def write_keyrecs(tmp_path, counts=None, broken_links=None):
    csv = tmp_path / "free-text.csv"
    with csv.open("w", encoding="utf-8") as file:
        file.write("participant,session,key1,key2,DU.key1.key1,DD.key1.key2,DU.key1.key2,UD.key1.key2\n")
        for user in range(1, 11):
            for session in (1, 2):
                size = (counts or {}).get((user, session), 200)
                key = "b" if (user, session) in (broken_links or ()) else "a"
                file.write(f"p{user:03},{session},a,{key},0.08,0.15,0.23,0.07\n" * size)
    return csv


def test_keyrecs_partition_and_cli_use_whole_recordings(tmp_path):
    csv = write_keyrecs(tmp_path)

    output = tmp_path / "report.json"
    assert main(["--keyrecs", str(csv), "--output", str(output)]) == 0
    report = json.loads(output.read_text(encoding="utf-8"))
    split = report["split"]
    assert len(split["train_ids"]) == 8
    assert len(set(split["train_ids"] + split["development_ids"] + split["test_ids"])) == 20
    assert "keyrecs-free:p001:2" in split["development_ids"]
    assert "keyrecs-free:p002:2" in split["test_ids"]
    assert "p010" not in report["enrolled_user_ids"]
    assert report["test_metrics"]["unknown_trials"] == 32
    assert report["test_metrics"]["equal_error_rate"] == 0.5


def test_keyrecs_does_not_split_a_single_recording():
    with pytest.raises(ValueError, match="two recordings"):
        keyrecs_split({"one": {"participant_id": "p1"}})


def test_missing_dataset_never_falls_back_to_playback(tmp_path):
    with pytest.raises(SystemExit) as exc:
        main(["--keyrecs", str(tmp_path / "missing.csv")])
    assert exc.value.code == 2


@pytest.mark.parametrize("short", [True, False])
def test_unusable_test_probe_keeps_profile_and_other_roles(tmp_path, capsys, short):
    csv = write_keyrecs(tmp_path)
    baseline = tmp_path / "baseline.json"
    assert main(["--keyrecs", str(csv), "--output", str(baseline)]) == 0
    before = json.loads(baseline.read_text(encoding="utf-8"))

    if short:
        write_keyrecs(tmp_path, counts={(4, 2): 99})
    else:
        write_keyrecs(tmp_path, broken_links={(4, 2)})
    output = tmp_path / "after.json"
    assert main(["--keyrecs", str(csv), "--latency", "--output", str(output)]) == 0
    assert "Excluded recordings: 1/20" in capsys.readouterr().out
    after = json.loads(output.read_text(encoding="utf-8"))
    sid = "keyrecs-free:p004:2"
    assert after["calibration"] == before["calibration"]
    assert after["enrolled_user_ids"] == before["enrolled_user_ids"]
    assert after["split"]["test_ids"] == [
        s for s in before["split"]["test_ids"] if s != sid
    ]
    assert after["test_metrics"]["genuine_trials"] == 6
    assert after["test_metrics"]["unknown_trials"] == 32
    excluded = after["keyrecs_quality"]["excluded_recordings"][sid]
    assert excluded["usable_windows"] == 0
    assert excluded["reason"] == (
        "too_few_samples" if short else "insufficient_transition_coverage"
    )
    assert len(excluded["session_sha256"]) == 64


def test_short_training_never_converts_a_known_probe_to_unknown(tmp_path):
    csv = write_keyrecs(tmp_path, counts={(1, 1): 199, (10, 1): 99})
    output = tmp_path / "report.json"
    assert main(["--keyrecs", str(csv), "--output", str(output)]) == 0
    report = json.loads(output.read_text(encoding="utf-8"))
    excluded = report["keyrecs_quality"]["excluded_recordings"]
    assert len(excluded) == 3
    assert excluded["keyrecs-free:p001:1"]["usable_windows"] == 1
    assert excluded["keyrecs-free:p001:2"]["reason"] == "training_profile_unavailable"
    assert "p001" not in report["enrolled_user_ids"]
    assert "p005" not in report["enrolled_user_ids"]
    assert "keyrecs-free:p010:2" in report["split"]["test_ids"]
    assert report["test_metrics"]["unknown_trials"] == 14
    assert report["calibration"]["development_metrics"]["unknown_trials"] == 28


def test_no_genuine_probes_still_stops_evaluation(tmp_path, capsys):
    csv = write_keyrecs(tmp_path, counts={(u, 2): 99 for u in (2, 4, 6, 8)})
    output = tmp_path / "report.json"
    with pytest.raises(SystemExit) as exc:
        main(["--keyrecs", str(csv), "--output", str(output)])
    assert exc.value.code == 2
    assert "both genuine and impostor" in capsys.readouterr().err
    assert not output.exists()
