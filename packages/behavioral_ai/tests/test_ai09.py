import json
from copy import deepcopy

import pytest

from packages.behavioral_ai.evaluation.__main__ import main
from packages.behavioral_ai.evaluation.experiment import run_experiment
from packages.behavioral_ai.evaluation.inputs import synthetic_inputs
from packages.behavioral_ai.evaluation.variations import (
    analyze_variations,
    first_alarm_ms,
    genuine_summary,
    replay_windows,
)
from packages.behavioral_ai.features import WINDOW_SIZE
from packages.behavioral_ai.training.profiles import train_profiles


def samples(count=WINDOW_SIZE, *, dd=150, flight=50):
    return [
        {
            "dwell_ms": 100,
            "down_down_ms": dd if i else None,
            "flight_ms": flight if i else None,
        }
        for i in range(count)
    ]


def test_slow_typing_keeps_dwell_and_adds_delay_to_both_transitions():
    source = samples(dd=200, flight=100)
    original = deepcopy(source)
    (window, time_ms), = replay_windows(source, "slower")
    assert window[1] == {"dwell_ms": 100, "down_down_ms": 250, "flight_ms": 150}
    assert time_ms == 99 * 250
    assert source == original


def test_serial_proxy_removes_overlap_and_preserves_gaps():
    source = samples(dd=80, flight=-20)
    source[2]["down_down_ms"] = source[2]["flight_ms"] = None
    (window, _), = replay_windows(source, "serial_proxy")
    assert window[1]["flight_ms"] == 0
    assert window[1]["down_down_ms"] == 100
    assert window[2]["down_down_ms"] is None
    assert window[2]["flight_ms"] is None


def test_pause_crossing_the_limit_breaks_the_link_but_keeps_elapsed_time():
    source = samples(dd=1100, flight=1000)
    (window, time_ms), = replay_windows(source, "pauses")
    assert window[19] == source[19]
    assert window[20]["flight_ms"] is None
    assert window[20]["down_down_ms"] is None
    assert time_ms == 99 * 1100 + 4 * 1000


def test_observation_clock_counts_each_boundary_once_and_preserves_tail():
    windows = list(replay_windows(samples(205), "baseline"))
    assert [len(window) for window, _ in windows] == [100, 100, 5]
    assert [ms for _, ms in windows] == [99 * 150, 199 * 150, 204 * 150]


def test_reject_unknown_variation():
    with pytest.raises(ValueError):
        list(replay_windows(samples(), "unavailable"))


def test_variations_do_not_mutate_sessions_or_recalibrate():
    sessions, split = synthetic_inputs()
    original = deepcopy(sessions)
    experiment = run_experiment(sessions, split)
    report = analyze_variations(sessions, experiment)
    assert report["threshold"] == experiment.calibration.threshold
    assert sessions == original
    assert report == analyze_variations(sessions, experiment)
    assert "unknown-test" not in json.dumps(report)
    baseline = report["conditions"]["baseline"]
    assert baseline["scored_windows"] == experiment.test_metrics.genuine_trials
    assert baseline["participants"] == 2
    assert baseline["sessions"] == 2
    assert report["conditions"]["slower"]["hours_at_risk"] == pytest.approx(
        baseline["hours_at_risk"] * 1.25
    )


@pytest.mark.parametrize("middle", ["low", None])
def test_interruption_breaks_consecutive_risk(middle):
    levels = ["elevated", "elevated", middle, "elevated", "elevated"]
    assert first_alarm_ms(enumerate(levels)) is None


def test_ai07_time_boundary_and_first_detection():
    stream = [(10000, "elevated"), (40000, "elevated"), (100000, "elevated")]
    assert first_alarm_ms(stream + [(110000, "elevated")]) == 100000
    stream[2] = (100001, "elevated")
    assert first_alarm_ms(stream) is None


def test_short_activity_and_low_coverage_have_no_rates():
    sessions, split = synthetic_inputs()
    profiles = train_profiles(sessions, split)
    record = {"participant_id": "a", "samples": samples(150, dd=None, flight=None)}
    summary = genuine_summary([record], profiles, 1, "baseline")
    assert summary["incomplete_intervals"] == 1
    assert summary["low_coverage_intervals"] == 1
    assert summary["insufficient_intervals"] == 2
    assert summary["scorable_sessions"] == 0
    assert summary["window_frr"] is None
    assert summary["multi_alert_rate"] is None
    assert summary["multi_alerts_per_hour"] is None


def test_sessions_do_not_share_evidence_and_only_first_alarm_counts():
    sessions, split = synthetic_inputs()
    profiles = train_profiles(sessions, split)
    records = [
        {"participant_id": "a", "samples": samples(count)}
        for count in [200, 100, 600]
    ]
    row = genuine_summary(records, profiles, 0, "baseline")
    assert row["scored_windows"] == row["elevated_windows"] == 9
    assert row["legacy_alert_sessions"] == 3
    assert row["multi_alert_sessions"] == 1
    assert row["multi_alert_rate"] == pytest.approx(1 / 3)
    expected_hours = (199 + 99 + 299) * 150 / 3_600_000
    assert row["hours_at_risk"] == pytest.approx(expected_hours)
    assert row["multi_alerts_per_hour"] == pytest.approx(1 / expected_hours)


def test_takeover_missing_middle_window_is_not_compressed():
    sessions, split = synthetic_inputs()
    unknown = next(sessions[s] for s in split.test_ids
                   if sessions[s]["participant_id"] == "unknown-test")
    unknown["samples"] = samples(200) + samples(dd=None, flight=None) + samples(200)
    report = analyze_variations(sessions, run_experiment(sessions, split))
    row = report["takeover"]["unknown"]
    assert row["streams"] == row["legacy_detected"] == 2
    assert row["insufficient_stream_intervals"] == 2
    assert row["multi_detected"] == 0
    assert row["median_multi_seconds"] is None
    unknown["samples"] += samples()
    report = analyze_variations(sessions, run_experiment(sessions, split))
    row = report["takeover"]["unknown"]
    assert row["multi_detected"] == 2
    assert row["multi_undetected"] == 0
    assert row["median_multi_seconds"] == pytest.approx((199 + 199 + 99) * 0.15)


def test_cli_is_opt_in_and_preserves_ai08_report(tmp_path, capsys):
    before, after = tmp_path / "before.json", tmp_path / "after.json"
    assert main(["--synthetic", "--output", str(before)]) == 0
    assert main(["--synthetic", "--variations", "--output", str(after)]) == 0
    data = json.loads(after.read_text(encoding="utf-8"))
    report = data.pop("variations")
    assert data == json.loads(before.read_text(encoding="utf-8"))
    assert report["policy"] == {
        "required_windows": 3, "window_seconds": 90, "cooldown_seconds": 30,
    }
    short = report["conditions"]["short_activity"]
    assert short["window_frr"] is None
    assert short["insufficient_intervals"] == 2
    assert "N/A" in capsys.readouterr().out


def test_keyrecs_cli_scored_replay_and_insufficient_tail(tmp_path):
    path = tmp_path / "free-text.csv"
    with path.open("w", encoding="utf-8") as file:
        file.write("participant,session,key1,key2,DU.key1.key1,DD.key1.key2,DU.key1.key2,UD.key1.key2\n")
        for user in range(1, 11):
            for session in (1, 2):
                dd = 0.15 if user % 5 else 0.25
                file.write(f"p{user:03},{session},a,a,0.08,{dd},{dd+0.08},{dd-0.08}\n" * 350)
    output = tmp_path / "report.json"
    assert main(["--keyrecs", str(path), "--variations", "--output", str(output)]) == 0
    report = json.loads(output.read_text(encoding="utf-8"))["variations"]
    baseline = report["conditions"]["baseline"]
    assert baseline["incomplete_intervals"] == 4
    assert baseline["elevated_windows"] == 0
    assert baseline["scored_windows"] == 12
    assert report["conditions"]["slower"]["multi_alert_sessions"] == 4
    assert report["takeover"]["unknown"]["multi_detected"] == 16
    assert report["takeover"]["enrolled"]["multi_detected"] == 0
