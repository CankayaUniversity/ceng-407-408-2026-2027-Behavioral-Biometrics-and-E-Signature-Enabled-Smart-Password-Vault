"""AI-11 aggregate plot data. Never publish the private trial report."""

import json
from bisect import bisect_right
from math import ceil

from .charts import render_charts
from .metrics import error_curve
from .reporting import session_digest


def plot_data(result, report):
    """Build deterministic display data from the same held-out comparisons."""
    metrics = report["test_metrics"]
    variations = report["variations"]
    threshold = result.calibration.threshold
    if not (metrics["threshold"] == variations["threshold"] == threshold):
        raise ValueError("Inconsistent evaluation thresholds.")

    genuine = sorted(t.distance for t in result.test_trials if t.is_genuine)
    impostor = sorted(t.distance for t in result.test_trials if not t.is_genuine)
    # Expand far enough to show both groups, even with highly unequal counts.
    p99 = max(group[ceil(len(group) * 0.99) - 1] for group in (genuine, impostor))
    limit = max(1, ceil(threshold * 1.1), int(p99) + 1)
    bins = 40

    def histogram(group):
        counts = [0] * (bins + 1)
        for value in group:
            counts[min(bins, int(value / limit * bins))] += 1
        return counts

    sweep = []
    for distance in sorted({threshold, *(limit * i / 200 for i in range(201))}):
        sweep.append({
            "distance": distance,
            "far": bisect_right(impostor, distance) / len(impostor),
            "frr": (len(genuine) - bisect_right(genuine, distance)) / len(genuine),
        })

    # Round display coordinates only. AI-08 EER still uses every tied score group.
    roc = []
    for _, far, frr in error_curve(result.test_trials):
        point = [round(far, 3), round(1 - frr, 3)]
        if not roc or point != roc[-1]:
            roc.append(point)

    data = {
        "version": 1,
        "source": report["data_source"],
        "scope": report["scope"],
        "feature_version": report["feature_version"],
        "model": report["model"]["name"],
        "protocol": report["protocol"],
        "split_counts": {key: len(ids) for key, ids in report["split"].items()},
        "input_sha256": session_digest({
            "split": report["split"],
            "sessions": report["session_content_sha256"],
            "quality": report.get("keyrecs_quality"),
        }),
        "calibration": report["calibration"],
        "test_metrics": metrics,
        "variations": variations,
        "roc_far_tar": roc,
        "sweep": sweep,
        "histogram": {
            "limit": limit,
            "bin_width": limit / bins,
            "genuine": histogram(genuine),
            "impostor": histogram(impostor),
        },
    }
    if "keyrecs_quality" in report:
        quality = report["keyrecs_quality"]
        data["keyrecs"] = {
            "input_recordings": quality["input_recordings"],
            "rejected_rows": quality["rejected_rows"],
            "excluded_recordings": len(quality["excluded_recordings"]),
        }
    return data


def summary_text(data):
    return json.dumps(data, indent=2, sort_keys=True, allow_nan=False)


def export_figures(directory, data):
    files = render_charts(data)
    files["summary.json"] = summary_text(data)
    directory.mkdir(parents=True, exist_ok=True)
    for name, content in files.items():
        (directory / name).write_text(content + "\n", encoding="utf-8", newline="\n")
