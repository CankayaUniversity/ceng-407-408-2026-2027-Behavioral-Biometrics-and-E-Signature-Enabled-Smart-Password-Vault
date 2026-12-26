import json

from apps.desktop.services import input_monitor
from apps.desktop.services.input_monitor import InputMonitor, TimingCollector


def press(collector, code, down, up):
    collector.down(code, down)
    return collector.up(code, up)


def test_single_key_has_no_transition_values():
    assert press(TimingCollector(), "a", 100, 180) == [
        {"dwell_ms": 80, "down_down_ms": None, "flight_ms": None}
    ]


def test_second_key_links_to_the_first():
    c = TimingCollector()
    press(c, "a", 100, 180)
    assert press(c, "b", 250, 320) == [
        {"dwell_ms": 70, "down_down_ms": 150, "flight_ms": 70}
    ]


def test_rollover_is_emitted_in_press_order_with_negative_flight():
    c = TimingCollector()
    c.down("a", 100)
    c.down("b", 150)
    assert c.up("a", 200) == [{"dwell_ms": 100, "down_down_ms": None, "flight_ms": None}]
    assert c.up("b", 230) == [{"dwell_ms": 80, "down_down_ms": 50, "flight_ms": -50}]


def test_matches_the_web_collector_rollover_example():
    # Same sequence as tests/live-behavior.test.mjs.
    c = TimingCollector()
    c.down("KeyA", 10)
    c.down("KeyB", 20)
    assert c.up("KeyB", 40) == []
    assert c.up("KeyA", 50) == [
        {"dwell_ms": 40, "down_down_ms": None, "flight_ms": None},
        {"dwell_ms": 20, "down_down_ms": 10, "flight_ms": -30},
    ]


def test_second_key_waits_until_the_first_is_released():
    c = TimingCollector()
    c.down("a", 100)
    c.down("b", 150)
    assert c.up("b", 190) == []
    assert [s["dwell_ms"] for s in c.up("a", 220)] == [120, 40]


def test_auto_repeat_does_not_create_extra_samples():
    c = TimingCollector()
    c.down("a", 100)
    c.down("a", 130)
    c.down("a", 160)
    assert c.up("a", 200) == [{"dwell_ms": 100, "down_down_ms": None, "flight_ms": None}]


def test_release_without_press_is_ignored():
    assert TimingCollector().up("a", 100) == []


def test_clock_going_backwards_resets():
    c = TimingCollector()
    c.down("a", 500)
    assert c.up("a", 400) == []
    assert c.pressed == {}


def test_long_pause_does_not_link_keys():
    c = TimingCollector()
    press(c, "a", 100, 150)
    assert press(c, "b", 5000, 5060) == [{"dwell_ms": 60, "down_down_ms": None, "flight_ms": None}]


def test_key_held_too_long_is_dropped():
    c = TimingCollector()
    assert press(c, "a", 100, 2600) == []


def make_monitor(clock):
    sent = []
    return InputMonitor(sent.append, clock=clock, listeners=lambda m: (_Fake(), _Fake())), sent


class _Fake:
    def start(self): self.on = True
    def stop(self): self.on = False


class Clock:
    def __init__(self): self.ms = 1000.0
    def __call__(self): return int(self.ms * 1e6)


def test_hundred_samples_are_sent_as_one_window():
    clock = Clock()
    monitor, sent = make_monitor(clock)
    for i in range(250):
        monitor.key_down("k")
        clock.ms += 90
        monitor.key_up("k")
        clock.ms += 110
    windows = [m for m in sent if m["type"] == "samples"]
    assert len(windows) == 2
    assert all(len(w["samples"]) == 100 for w in windows)
    assert len(monitor.buffer) == 50


def test_nothing_that_identifies_a_key_leaves_the_process():
    clock = Clock()
    monitor, sent = make_monitor(clock)
    for i in range(100):
        monitor.key_down("SECRET-KEY-NAME")
        clock.ms += 80
        monitor.key_up("SECRET-KEY-NAME")
        clock.ms += 120
    monitor.mouse_event()
    monitor.heartbeat()
    wire = json.dumps(sent)
    assert "SECRET" not in wire
    for message in sent:
        if message["type"] == "samples":
            assert all(set(s) == {"dwell_ms", "down_down_ms", "flight_ms"} for s in message["samples"])


def test_heartbeat_counts_and_idle_time():
    clock = Clock()
    monitor, sent = make_monitor(clock)
    monitor.key_down("a")
    clock.ms += 50
    monitor.key_up("a")
    monitor.mouse_event()
    monitor.mouse_event()
    clock.ms += 3000
    monitor.heartbeat()
    assert sent[-1] == {"type": "activity", "keys": 1, "mouse": 2, "idle_ms": 3000, "progress": 1}
    clock.ms += 1000
    monitor.heartbeat()
    assert sent[-1] == {"type": "activity", "keys": 0, "mouse": 0, "idle_ms": 4000, "progress": 1}


def test_start_and_stop_run_both_listeners():
    clock = Clock()
    monitor, _ = make_monitor(clock)
    monitor.start()
    listeners = monitor.running
    assert len(listeners) == 2 and all(l.on for l in listeners)
    monitor.stop()
    assert not any(l.on for l in listeners) and monitor.running == []


def test_permission_is_not_required_off_macos(monkeypatch):
    monkeypatch.setattr(input_monitor.sys, "platform", "win32")
    assert input_monitor.input_permission() == "unsupported"


def test_denied_permission_stops_before_listening(monkeypatch, capsys):
    monkeypatch.setattr(input_monitor, "input_permission", lambda request=False: "denied")
    assert input_monitor.main() == 3
    lines = [json.loads(line) for line in capsys.readouterr().out.splitlines()]
    assert lines == [
        {"type": "ready", "permission": "denied"},
        {"type": "error", "code": "INPUT_MONITORING_DENIED"},
    ]


def test_heartbeat_reports_progress_toward_the_next_window_and_resets_after_it():
    clock = Clock()
    monitor, sent = make_monitor(clock)
    for index in range(7):
        monitor.key_down(f"k{index}")
        clock.ms += 40
        monitor.key_up(f"k{index}")
        clock.ms += 60
    monitor.heartbeat()
    assert sent[-1]["progress"] == 7
    for index in range(100):
        monitor.key_down(f"m{index}")
        clock.ms += 40
        monitor.key_up(f"m{index}")
        clock.ms += 60
    monitor.heartbeat()
    assert any(message["type"] == "samples" for message in sent)
    assert sent[-1]["progress"] == 7


def test_an_unfinished_window_is_dropped_after_a_long_idle_gap(monkeypatch):
    # Someone else may sit down after the gap: their keys must not share a
    # window with the keys typed before it.
    monkeypatch.setenv("HEISENBERG_ATTENTION_IDLE_MS", "15000")
    now = [0]
    sent = []
    monitor = InputMonitor(sent.append, clock=lambda: now[0])

    def type_keys(count):
        for index in range(count):
            now[0] += 100_000_000
            monitor.key_down(index)
            now[0] += 50_000_000
            monitor.key_up(index)

    type_keys(60)
    now[0] += 5_000_000_000  # an ordinary pause keeps the window
    type_keys(20)
    assert len(monitor.buffer) == 80
    now[0] += 16_000_000_000
    monitor.mouse_event()
    assert monitor.buffer == []
    type_keys(99)
    assert sent == []
    type_keys(1)
    assert len(sent[0]["samples"]) == 100


def test_idle_limit_uses_the_attention_setting():
    limit = input_monitor.idle_limit_ms
    assert limit({"HEISENBERG_ATTENTION_IDLE_MS": "15000"}) == 15_000
    for value in ("", "abc", "10", "99999999"):
        assert limit({"HEISENBERG_ATTENTION_IDLE_MS": value}) == input_monitor.DEFAULT_IDLE_MS
