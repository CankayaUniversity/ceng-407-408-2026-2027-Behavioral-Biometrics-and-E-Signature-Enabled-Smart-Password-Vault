"""Standalone SVG figures for the offline evaluation, using the standard library."""

from math import ceil
from xml.sax.saxutils import escape

INK, MUTED, GRID = "#102840", "#425b70", "#d7e1e8"
TEAL, ORANGE, BLUE = "#00776f", "#c24e16", "#334fbc"
LEFT, RIGHT, TOP, BOTTOM = 98, 964, 202, 482


class Chart:
    def __init__(self, data, number, title, subtitle):
        self.parts = [
            '<svg xmlns="http://www.w3.org/2000/svg" width="1040" height="620" '
            'viewBox="0 0 1040 620" font-family="Arial, sans-serif" role="img">',
            f'<title>{escape(title)}</title><desc>{escape(subtitle)}</desc>',
            '<rect width="1040" height="620" fill="white"/>',
        ]
        threshold = data["test_metrics"]["threshold"]
        self.text(48, 42, f"HEISENBERG   /   AI-11     •     {number:02} / 05", TEAL, 15, bold=True)
        self.text(992, 42, f"TEST SPLIT     /     Threshold {threshold:.6g}", MUTED, 15, "end")
        self.text(48, 91, title, INK, 33, bold=True)
        self.text(48, 124, subtitle, MUTED, 18)
        self.line(48, 552, 992, 552)
        self.text(48, 602, f"{data['source']}    /    Development evaluation only", MUTED, 14)
        self.text(992, 602, "No human false-accept claim", MUTED, 14, "end")

    def text(self, x, y, value, color=INK, size=16, anchor="start", bold=False):
        self.parts.append(
            f'<text x="{x:.2f}" y="{y}" text-anchor="{anchor}" fill="{color}" '
            f'font-weight="{700 if bold else 400}" font-size="{size}">{escape(str(value))}</text>'
        )

    def line(self, x, y, x2, y2, color=GRID, width=1, dash=""):
        self.parts.append(
            f'<line x1="{x:.2f}" y1="{y:.2f}" x2="{x2:.2f}" y2="{y2:.2f}" '
            f'stroke="{color}" stroke-width="{width}" stroke-dasharray="{dash or "none"}"/>'
        )

    def dot(self, x, y, color, radius=6):
        self.parts.append(
            f'<circle cx="{x:.2f}" cy="{y:.2f}" r="{radius}" fill="{color}" '
            'stroke="white" stroke-width="2"/>'
        )

    def curve(self, points, color, dashed=False):
        coords = " ".join(f"{x:.2f},{y:.2f}" for x, y in points)
        dash = "8 4" if dashed else "none"
        self.parts.append(
            f'<polyline points="{coords}" stroke="{color}" stroke-width="3.5" '
            f'stroke-dasharray="{dash}" stroke-linejoin="round" fill="none"/>'
        )

    def legend(self, x, color, label, dash=""):
        self.line(x, 163, x + 28, 163, color, 4, dash)
        self.text(x + 38, 169, label, color, bold=True)

    def finish(self, note):
        self.text(48, 578, note, MUTED, 15)
        return "\n".join(self.parts + ["</svg>"])


def x_pos(fraction):
    return LEFT + (RIGHT - LEFT) * fraction


def y_pos(fraction):
    return BOTTOM - (BOTTOM - TOP) * fraction


def axes(chart, xlabel, xmax=1, ymax=1, percent=False):
    for i in range(6):
        x, y = x_pos(i / 5), y_pos(i / 5)
        chart.line(LEFT, y, RIGHT, y)
        chart.text(LEFT - 14, y + 5, f"{ymax*i/5:.0%}", MUTED, 15, "end")
        label = f"{i/5:.0%}" if percent else f"{xmax*i/5:g}"
        chart.text(x, BOTTOM + 25, label, MUTED, 15, "middle")
    chart.text(x_pos(0.5), 536, xlabel, MUTED, 16, "middle", True)


def trial_note(m):
    return f"Held-out comparisons    /    {m['genuine_trials']:,} genuine    •    {m['impostor_trials']:,} impostor"


def roc(data):
    m = data["test_metrics"]
    far, tar = m["false_acceptance_rate"], 1 - m["false_rejection_rate"]
    chart = Chart(data, 1, "Receiver operating characteristic", trial_note(m))
    chart.legend(48, TEAL, "True acceptance rate")
    chart.dot(330, 163, BLUE, 7)
    chart.text(346, 169, f"Selected point    FAR {far:.2%}    /    TAR {tar:.2%}", BLUE, bold=True)
    axes(chart, "False acceptance rate", percent=True)
    chart.line(LEFT, BOTTOM, RIGHT, TOP, MUTED, 1.5, "6 6")
    chart.curve(((x_pos(x), y_pos(y)) for x, y in data["roc_far_tar"]), TEAL)
    chart.dot(x_pos(far), y_pos(tar), BLUE, 8)
    return chart.finish("The diagonal marks chance performance. The marker uses the development threshold.")


def sweep(data):
    m = data["test_metrics"]
    xmax = data["histogram"]["limit"]
    chart = Chart(data, 2, "Error rates across thresholds", trial_note(m))
    chart.legend(48, TEAL, "False acceptance")
    chart.legend(288, ORANGE, "False rejection", "8 4")
    chart.legend(518, BLUE, "Selected threshold", "4 4")
    chart.text(987, 169, f"EER {m['equal_error_rate']:.2%}", INK, 18, "end", True)
    axes(chart, "Distance threshold   /   accept at or below threshold", xmax)
    x = x_pos(m["threshold"] / xmax)
    chart.line(x, TOP, x, BOTTOM, BLUE, 2, "4 4")
    for key, color in (("far", TEAL), ("frr", ORANGE)):
        points = [(x_pos(row["distance"] / xmax), y_pos(row[key])) for row in data["sweep"]]
        chart.curve(points, color, key == "frr")
    return chart.finish("The display samples the threshold range. EER uses the full test sweep and does not set the threshold.")


def distributions(data):
    hist = data["histogram"]
    m = data["test_metrics"]
    chart = Chart(data, 3, "Distance distributions", trial_note(m))
    chart.legend(48, TEAL, "Genuine")
    chart.legend(233, ORANGE, "Impostor")
    chart.legend(418, BLUE, "Selected threshold", "4 4")
    chart.text(988, 169, "Share within each group", MUTED, 16, "end")
    peak = max(max(hist[k][:-1]) / sum(hist[k]) for k in ("genuine", "impostor"))
    ymax = max(0.05, ceil(peak * 20) / 20)
    axes(chart, "Standardized RMS distance   /   lower means closer", hist["limit"], ymax)
    width = (RIGHT - LEFT) / (len(hist["genuine"]) - 1)
    for offset, (name, color) in enumerate((("genuine", TEAL), ("impostor", ORANGE))):
        counts = hist[name]
        total = sum(counts)
        for i, count in enumerate(counts[:-1]):
            x = LEFT + (i + 0.25 + 0.5 * offset) * width
            chart.line(x, BOTTOM, x, y_pos(count / total / ymax), color, width * 0.43)
    x = x_pos(m["threshold"] / hist["limit"])
    chart.line(x, TOP, x, BOTTOM, BLUE, 2.5, "4 4")
    return chart.finish(
        f"Bin width {hist['bin_width']:g}. Outside the plot (≥ {hist['limit']}): "
        f"{hist['genuine'][-1]:,} genuine and {hist['impostor'][-1]:,} impostor comparisons."
    )


def alarms(data):
    variations = data["variations"]
    rows = variations["conditions"]
    policy = variations["policy"]
    chart = Chart(data, 4, "False alarms during genuine typing",
                  f"Sessions with an alarm   /   {rows['baseline']['participants']} participants"
                  "   •   Modified timings are simulated")
    chart.legend(48, ORANGE, "Single window")
    chart.legend(264, TEAL, f"{policy['required_windows']} consecutive windows in {policy['window_seconds']} s")
    chart.text(925, 169, "Alerted / scored", MUTED, 15, "middle")
    labels = {"baseline": "Original", "slower": "Slower typing", "serial_proxy": "Serial proxy",
              "pauses": "Added pauses", "short_activity": "Short activity"}
    for i in range(5):
        x = 242 + 140 * i
        chart.line(x, 196, x, 496)
        chart.text(x, 522, f"{i * 25}%", MUTED, 15, "middle")
    for i, (key, label) in enumerate(labels.items()):
        row = rows[key]
        y = 220 + 64 * i
        chart.text(48, y + 5, label, bold=True)
        total = row["scorable_sessions"]
        if not total:
            chart.text(258, y + 5, f"N/A    •    {row['insufficient_intervals']} insufficient intervals", MUTED)
            continue
        for field, delta, color in (("legacy_alert_sessions", -10, ORANGE),
                                    ("multi_alert_sessions", 11, TEAL)):
            count = row[field]
            chart.line(242, y + delta, 242 + 560 * count / total, y + delta, color, 12)
            chart.text(925, y + delta + 5, f"{count} / {total}", color, 16, "middle", True)
    return chart.finish("One alarm at most per replay. Actual one-handed use, keyboard and language changes lack labels.")


def detection(data):
    rows = data["variations"]["takeover"]
    chart = Chart(data, 5, "Time to the first multi-window alarm",
                  "Simulated takeover   /   Median among detected streams, in replay seconds")
    maximum = max(row["median_multi_seconds"] or 0 for row in rows.values())
    scale = max(10, ceil(maximum / 10) * 10)
    chart.text(48, 189, "Source", MUTED, 16, bold=True)
    chart.text(245, 189, "Median delay in seconds", MUTED, 16, bold=True)
    chart.text(899, 189, "Detected / total", MUTED, 16, "middle", True)
    for i in range(6):
        x = 245 + 84 * i
        chart.line(x, 212, x, 440)
        chart.text(x, 467, f"{scale*i/5:g}", MUTED, 15, "middle")
    for key, y, label in (("enrolled", 263, "Enrolled"), ("unknown", 387, "Unknown")):
        row = rows[key]
        chart.text(48, y, label, INK, 19, bold=True)
        chart.text(48, y + 25, f"{row['sessions']} sessions", MUTED, 15)
        delay = row["median_multi_seconds"]
        if delay is None:
            chart.text(260, y + 5, "N/A    •    No detections", MUTED)
        else:
            end = 245 + 420 * delay / scale
            chart.line(245, y, end, y, TEAL, 16)
            chart.dot(end, y, TEAL, 10)
            chart.text(end + 18, y + 6, f"{delay:.2f} s", TEAL, 17, bold=True)
        spread = row["middle_half_seconds"]
        if delay is not None:
            interval = f"{spread[0]:.2f}–{spread[1]:.2f} s" if spread else "N/A"
            chart.text(256, y + 34, f"Middle 50%    {interval}", MUTED, 15)
        chart.text(899, y, f"{row['multi_detected']:,} / {row['streams']:,}", INK, 19, "middle", True)
        chart.text(899, y + 25, f"{row['multi_undetected']:,} missed", MUTED, 15, "middle")
    chart.text(48, 521, "Each stream pairs a test recording with a different enrolled profile.", MUTED)
    return chart.finish("Replay time excludes unknown gaps. Shared recordings make these streams statistically dependent.")


def render_charts(data):
    return {
        "roc.svg": roc(data),
        "threshold-sweep.svg": sweep(data),
        "score-distributions.svg": distributions(data),
        "false-alarms.svg": alarms(data),
        "detection-latency.svg": detection(data),
    }
