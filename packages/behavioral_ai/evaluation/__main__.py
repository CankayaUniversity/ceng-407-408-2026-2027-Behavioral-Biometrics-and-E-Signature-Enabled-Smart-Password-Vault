"""Command-line entry point for session-based evaluation."""

import argparse
import json
from pathlib import Path

from packages.behavioral_ai.datasets.keyrecs import load_free_text
from packages.behavioral_ai.evaluation.experiment import run_experiment
from packages.behavioral_ai.evaluation.figures import export_figures, plot_data
from packages.behavioral_ai.evaluation.final_report import publish_report
from packages.behavioral_ai.evaluation.inputs import prepare_keyrecs, synthetic_inputs
from packages.behavioral_ai.evaluation.latency import verification_latency
from packages.behavioral_ai.evaluation.reporting import build_report, session_digest
from packages.behavioral_ai.evaluation.variations import analyze_variations, print_variations
from packages.behavioral_ai.training.sessions import load_sessions
from packages.behavioral_ai.training.splits import split_sessions


def load_split(path, sessions):
    manifest = json.loads(Path(path).read_text(encoding="utf-8"))

    required = {"train_ids", "development_ids", "test_ids"}

    if not isinstance(manifest, dict) or set(manifest) != required:
        raise ValueError(
            "Split file must contain exactly train_ids, "
            "development_ids, and test_ids."
        )

    return split_sessions(sessions, **manifest)


def main(argv=None):
    parser = argparse.ArgumentParser(
        description="Train and evaluate using separate recording sessions."
    )
    source = parser.add_mutually_exclusive_group(required=True)
    source.add_argument("--sessions", type=Path, help="Local JSON session directory.")
    source.add_argument("--synthetic", action="store_true", help="Run playback checks.")
    source.add_argument("--keyrecs", type=Path, help="Local KeyRecs free-text CSV.")
    parser.add_argument("--split", type=Path, help="Required with --sessions only.")
    parser.add_argument("--output", type=Path, help="Save a new local JSON report.")
    parser.add_argument("--latency", action="store_true", help="Print verification timings.")
    parser.add_argument(
        "--variations", action="store_true", help="Run AI-09 offline typing variations."
    )
    parser.add_argument(
        "--figures", type=Path, metavar="DIR",
        help="Regenerate AI-11 SVGs and aggregate JSON, including AI-09 variations.",
    )
    parser.add_argument(
        "--report", action="store_true",
        help="Rebuild the frozen AI-10 report, aggregate summary and all figures.",
    )
    args = parser.parse_args(argv)
    if args.report:
        if not args.keyrecs or args.figures or args.output:
            parser.error("--report requires --keyrecs and manages its own output paths.")
        args.variations = True
    if bool(args.sessions) != bool(args.split):
        parser.error("--sessions and --split must be used together.")

    if args.figures:
        args.variations = True
        if args.output and args.output.resolve().is_relative_to(args.figures.resolve()):
            parser.error("Keep the private --output report outside --figures.")
        if args.sessions and args.figures.resolve() == args.sessions.resolve():
            parser.error("Keep figures outside the session input directory.")

    try:
        if args.synthetic:
            sessions, split = synthetic_inputs()
            source_name = "synthetic-playback-v1"
        elif args.keyrecs:
            recordings, rejected = load_free_text(args.keyrecs)
            sessions, split, excluded = prepare_keyrecs(recordings)
            source_name = "keyrecs-free-v2"
            print(f"Rejected CSV rows: {rejected}")
            print(f"Excluded recordings: {len(excluded)}/{len(recordings)}")
            for sid, info in excluded.items():
                info["session_sha256"] = session_digest(recordings[sid])
                print(
                    f"  {sid} ({info['role']}): {info['reason']}, "
                    f"usable windows {info['usable_windows']}, "
                    f"required {info['required_windows']}"
                )
        else:
            if args.output and args.output.parent.resolve() == args.sessions.resolve():
                raise ValueError("Store the report outside the session input directory.")
            sessions = load_sessions(args.sessions)
            split = load_split(args.split, sessions)
            source_name = "session-json"

        result = run_experiment(sessions, split)
        report = build_report(result, sessions, source=source_name)
        if args.keyrecs:
            report["keyrecs_quality"] = {
                "input_recordings": len(recordings),
                "rejected_rows": rejected,
                "excluded_recordings": excluded,
            }
        if args.variations:
            report["variations"] = analyze_variations(sessions, result)
        if args.latency:
            latency = verification_latency(sessions, result)
        if args.output:
            serialized = json.dumps(
                report, indent=2, sort_keys=True, ensure_ascii=False, allow_nan=False
            )
            args.output.parent.mkdir(parents=True, exist_ok=True)
            with args.output.open("x", encoding="utf-8") as file:
                file.write(serialized + "\n")
            print(f"Report saved: {args.output}")
        if args.report:
            path = publish_report(plot_data(result, report))
            print(f"AI-10 report and figures saved: {path}")
        elif args.figures:
            export_figures(args.figures, plot_data(result, report))
            print(f"Figures and aggregate summary saved: {args.figures}")

    except (OSError, UnicodeError, ValueError, TypeError, KeyError, OverflowError) as error:
        parser.exit(2, f"Error: {error}\n")

    print(f"Source: {source_name}. {report['scope']}")
    print(f"Selected threshold: {result.calibration.threshold}")
    metrics = report["test_metrics"]
    for label, errors, total, rate in (
        ("FRR", "false_rejections", "genuine_trials", "false_rejection_rate"),
        ("FAR", "false_acceptances", "impostor_trials", "false_acceptance_rate"),
        ("enrolled FAR", "enrolled_false_acceptances", "enrolled_impostor_trials",
         "enrolled_false_acceptance_rate"),
        ("unknown FAR", "unknown_false_acceptances", "unknown_trials",
         "unknown_false_acceptance_rate"),
    ):
        value = f"{metrics[rate]:.4%}" if metrics[total] else "N/A"
        print(f"Test {label}: {value} ({metrics[errors]}/{metrics[total]})")
    print(f"Test EER: {metrics['equal_error_rate']:.4%}")
    print(
        f"True accepts: {metrics['true_acceptances']}, "
        f"true rejects: {metrics['true_rejections']}"
    )
    if args.latency:
        print(f"Verification latency ({latency['windows']} windows): "
              f"median {latency['median_ms']:.4f} ms, p95 {latency['p95_ms']:.4f} ms")
    if args.variations:
        print_variations(report["variations"])
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
