"""System-wide keyboard and mouse timing capture.

Only press/release times leave this module. Which key was pressed is used in
memory to pair a press with its release and is never stored or sent. Mouse
events are only counted.

Output is one JSON object per line on stdout:
  {"type": "ready", "permission": "granted"|"denied"|"unknown"|"unsupported"}
  {"type": "samples", "samples": [{dwell_ms, down_down_ms, flight_ms}, ...]}  (100 per message)
  {"type": "activity", "keys": n, "mouse": n, "idle_ms": n, "progress": n}   (every second)
      progress = samples collected toward the next 100-sample window
  {"type": "error", "code": "..."}
The process stops when stdin closes, so it never outlives the desktop app.
"""
import json
import os
import sys
import threading
import time

WINDOW_SIZE = 100
MAX_HELD = 32
MAX_GAP_MS = 2000
HEARTBEAT_S = 1.0
DEFAULT_IDLE_MS = 120_000


def idle_limit_ms(env=os.environ):
    """The idle gap that starts attention mode (same setting as attention.cjs)."""
    value = env.get("HEISENBERG_ATTENTION_IDLE_MS", "")
    if value.isascii() and value.isdigit() and 5_000 <= int(value) <= 3_600_000:
        return int(value)
    return DEFAULT_IDLE_MS


class _Press:
    __slots__ = ("down", "up", "previous")

    def __init__(self, down, previous):
        self.down = down
        self.up = None
        self.previous = previous


class TimingCollector:
    """Port of apps/web/src/behavior/timing.ts. Times are in milliseconds."""

    def __init__(self):
        self.reset()

    def reset(self):
        self.pressed = {}
        self.pending = []
        self.previous = None
        self.last_time = -1.0

    def down(self, code, now):
        if now < self.last_time:
            self.reset()
            return
        if (
            len(self.pressed) >= MAX_HELD
            or len(self.pending) >= WINDOW_SIZE
            or (self.previous and now - self.previous.down > MAX_GAP_MS)
            or any(now - p.down > MAX_GAP_MS for p in self.pressed.values())
        ):
            self.reset()
        self.last_time = now
        if code in self.pressed:  # auto-repeat of a held key
            return
        press = _Press(now, self.previous)
        self.pressed[code] = press
        self.pending.append(press)
        self.previous = press

    def up(self, code, now):
        if now < self.last_time:
            self.reset()
            return []
        self.last_time = now
        press = self.pressed.pop(code, None)
        if press is None:
            return []
        press.up = now
        samples = []
        while self.pending:
            first = self.pending[0]
            prior = first.previous
            if first.up is None or (prior is not None and prior.up is None):
                break
            self.pending.pop(0)
            dwell = first.up - first.down
            linked = (
                prior is not None
                and prior.up is not None
                and prior.up > prior.down
                and prior.up - prior.down <= MAX_GAP_MS
            )
            if 0 < dwell <= MAX_GAP_MS:
                samples.append({
                    "dwell_ms": dwell,
                    "down_down_ms": first.down - prior.down if linked else None,
                    "flight_ms": first.down - prior.up if linked else None,
                })
            first.previous = None
        return samples


def input_permission(request=False):
    """macOS Input Monitoring state. Other systems need no permission."""
    if sys.platform != "darwin":
        return "unsupported"
    try:
        from ctypes import c_uint32, cdll

        iokit = cdll.LoadLibrary("/System/Library/Frameworks/IOKit.framework/IOKit")
        listen = c_uint32(1)  # kIOHIDRequestTypeListenEvent
        state = {0: "granted", 1: "denied", 2: "unknown"}.get(iokit.IOHIDCheckAccess(listen), "unknown")
        if request and state == "unknown":
            iokit.IOHIDRequestAccess(listen)
        return state
    except Exception:
        return "unknown"


class InputMonitor:
    def __init__(self, emit, clock=time.monotonic_ns, listeners=None):
        self.emit = emit
        self.clock = clock
        self.collector = TimingCollector()
        self.buffer = []
        self.keys = 0
        self.mouse = 0
        self.last_input = clock()
        self.idle_limit = idle_limit_ms()
        self.lock = threading.Lock()
        self._listeners = listeners
        self.running = []

    def now_ms(self):
        return self.clock() / 1e6

    def touch(self):
        """Note an input. After a long idle gap the next keys may be someone
        else's, so an unfinished window never mixes both sides of the gap."""
        now = self.clock()
        if (now - self.last_input) / 1e6 >= self.idle_limit:
            self.buffer.clear()
            self.collector.reset()
        self.last_input = now

    def key_down(self, code):
        with self.lock:
            self.keys += 1
            self.touch()
            self.collector.down(code, self.now_ms())

    def key_up(self, code):
        with self.lock:
            self.touch()
            self.buffer.extend(self.collector.up(code, self.now_ms()))
            batches = []
            while len(self.buffer) >= WINDOW_SIZE:
                batches.append(self.buffer[:WINDOW_SIZE])
                del self.buffer[:WINDOW_SIZE]
        for batch in batches:
            self.emit({"type": "samples", "samples": batch})

    def mouse_event(self):
        with self.lock:
            self.mouse += 1
            self.touch()

    def heartbeat(self):
        with self.lock:
            keys, mouse = self.keys, self.mouse
            self.keys = self.mouse = 0
            idle_ms = int((self.clock() - self.last_input) / 1e6)
            progress = len(self.buffer)
        self.emit({"type": "activity", "keys": keys, "mouse": mouse, "idle_ms": idle_ms, "progress": progress})

    def start(self):
        if self._listeners is not None:
            keyboard_listener, mouse_listener = self._listeners(self)
        else:
            from pynput import keyboard, mouse

            keyboard_listener = keyboard.Listener(
                on_press=self.key_down, on_release=self.key_up
            )
            mouse_listener = mouse.Listener(
                on_move=lambda *a: self.mouse_event(),
                on_click=lambda *a: self.mouse_event(),
                on_scroll=lambda *a: self.mouse_event(),
            )
        self.running = [keyboard_listener, mouse_listener]
        for listener in self.running:
            listener.start()

    def stop(self):
        for listener in self.running:
            listener.stop()
        self.running = []


def main():
    out_lock = threading.Lock()

    def emit(message):
        with out_lock:
            sys.stdout.write(json.dumps(message, separators=(",", ":")) + "\n")
            sys.stdout.flush()

    permission = input_permission(request=True)
    emit({"type": "ready", "permission": permission})
    if permission == "denied":
        emit({"type": "error", "code": "INPUT_MONITORING_DENIED"})
        return 3

    monitor = InputMonitor(emit)
    try:
        monitor.start()
    except Exception:
        emit({"type": "error", "code": "LISTENER_UNAVAILABLE"})
        return 4

    stop = threading.Event()

    def watch_parent():
        # EOF on stdin means the desktop app is gone.
        for _ in sys.stdin:
            pass
        stop.set()

    threading.Thread(target=watch_parent, daemon=True).start()
    while not stop.wait(HEARTBEAT_S):
        monitor.heartbeat()
    monitor.stop()
    return 0


if __name__ == "__main__":
    sys.exit(main())
