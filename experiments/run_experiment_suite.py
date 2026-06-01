# experiments/run_experiment_suite.py
from __future__ import annotations

import argparse
import json
import subprocess
import sys
from pathlib import Path
from typing import Any

import pandas as pd


DEFAULT_CONTROLLERS = ["fixed_time", "queue_based", "max_pressure", "risk_aware"]
REPORT_PRIMARY_KEYS = [
    "mean_risk",
    "max_risk",
    "delay_risk",
    "imbalance_risk",
    "network_stress_risk",
    "time_above_threshold",
    "avg_delay",
    "avg_travel_time",
    "avg_queue_length",
    "total_throughput",
    "speed_variance",
    "avg_congestion_risk",
    "avg_instability_risk",
    "avg_spillback_risk",
    "avg_sync_time",
]


def load_json(path: Path) -> dict[str, Any]:
    with path.open("r", encoding="utf-8") as f:
        return json.load(f)


def save_json(path: Path, data: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8") as f:
        json.dump(data, f, indent=2, ensure_ascii=False)


def parse_args():
    parser = argparse.ArgumentParser(description="Run controller comparison experiments for the SUMO digital twin system.")
    parser.add_argument("--plan", default="experiments/experiment_plan.json", help="JSON experiment plan")
    parser.add_argument("--controllers", nargs="+", default=None, choices=DEFAULT_CONTROLLERS, help="override controller list")
    parser.add_argument("--steps", type=int, default=None, help="override steps in plan")
    parser.add_argument("--repeats", type=int, default=None, help="override repeats in plan")
    parser.add_argument("--control-interval", type=int, default=None, help="override control interval in plan")
    parser.add_argument("--print-interval", type=int, default=None, help="override main.py print interval in plan; 0 disables runtime metric print")
    parser.add_argument("--gui", action="store_true", help="run SUMO GUI instead of nogui")
    parser.add_argument("--python", default=sys.executable, help="Python executable used to launch main.py")
    parser.add_argument("--dry-run", action="store_true", help="print commands without executing")
    return parser.parse_args()


def plan_value(args, plan: dict, key: str, default=None):
    cli_name = key.replace("-", "_")
    cli_value = getattr(args, cli_name, None)
    return cli_value if cli_value is not None else plan.get(key, default)


def run_command(cmd: list[str], dry_run: bool = False) -> None:
    print("\n[RUN]", " ".join(cmd))
    if dry_run:
        return
    subprocess.run(cmd, check=True)


def build_run_command(
    py: str,
    scenario: dict,
    controller: str,
    run_id: int,
    steps: int,
    control_interval: int,
    print_interval: int,
    nogui: bool,
    output_root: Path,
) -> tuple[list[str], Path, Path]:
    scenario_name = scenario["name"]
    run_base = output_root / scenario_name / controller / f"run_{run_id:02d}"
    metrics_out = run_base.with_name(run_base.name + "_metrics.csv")
    summary_out = run_base.with_name(run_base.name + "_summary.json")

    cmd = [
        py,
        "main.py",
        "--scenario-name", scenario_name,
        "--controller", controller,
        "--run-id", str(run_id),
        "--config", scenario["config"],
        "--net-file", scenario["net_file"],
        "--steps", str(steps),
        "--control-interval", str(control_interval),
        "--print-interval", str(print_interval),
        "--metrics-out", str(metrics_out),
        "--summary-out", str(summary_out),
    ]
    if scenario.get("scenario_config"):
        cmd.extend(["--scenario-config", scenario["scenario_config"]])

    if nogui:
        cmd.append("--nogui")

    return cmd, metrics_out, summary_out


def load_summaries(summary_paths: list[Path]) -> pd.DataFrame:
    rows = []
    for path in summary_paths:
        if not path.exists():
            print(f"[WARN] Missing summary: {path}")
            continue
        row = load_json(path)
        row["summary_path"] = str(path)
        rows.append(row)
    return pd.DataFrame(rows)


def summarize_by_controller(df: pd.DataFrame) -> pd.DataFrame:
    numeric_cols = [col for col in df.columns if pd.api.types.is_numeric_dtype(df[col])]
    group_keys = ["scenario", "controller"]
    keep_cols = [col for col in REPORT_PRIMARY_KEYS if col in numeric_cols]
    extra_cols = [col for col in numeric_cols if col not in keep_cols and col not in ["run_id", "steps_requested", "control_interval"]]
    ordered_numeric = keep_cols + extra_cols

    mean_df = df.groupby(group_keys)[ordered_numeric].mean(numeric_only=True).reset_index()
    count_df = df.groupby(group_keys).size().reset_index(name="n_runs")
    return count_df.merge(mean_df, on=group_keys, how="left")


def compute_risk_reduction(controller_summary: pd.DataFrame) -> pd.DataFrame:
    rows = []
    for scenario, sdf in controller_summary.groupby("scenario"):
        proposed = sdf[sdf["controller"] == "risk_aware"]
        if proposed.empty:
            continue
        proposed_row = proposed.iloc[0]

        for _, baseline in sdf[sdf["controller"] != "risk_aware"].iterrows():
            base_mean = float(baseline.get("mean_risk", 0.0) or 0.0)
            prop_mean = float(proposed_row.get("mean_risk", 0.0) or 0.0)
            base_delay = float(baseline.get("avg_delay", 0.0) or 0.0)
            prop_delay = float(proposed_row.get("avg_delay", 0.0) or 0.0)
            base_queue = float(baseline.get("avg_queue_length", 0.0) or 0.0)
            prop_queue = float(proposed_row.get("avg_queue_length", 0.0) or 0.0)
            base_travel = float(baseline.get("avg_travel_time", 0.0) or 0.0)
            prop_travel = float(proposed_row.get("avg_travel_time", 0.0) or 0.0)
            base_throughput = float(baseline.get("total_throughput", 0.0) or 0.0)
            prop_throughput = float(proposed_row.get("total_throughput", 0.0) or 0.0)

            rows.append({
                "scenario": scenario,
                "baseline_controller": baseline["controller"],
                "proposed_controller": "risk_aware",
                "baseline_mean_risk": base_mean,
                "proposed_mean_risk": prop_mean,
                "risk_reduction_pct": 0.0 if base_mean <= 0 else (base_mean - prop_mean) / base_mean * 100.0,
                "baseline_avg_delay": base_delay,
                "proposed_avg_delay": prop_delay,
                "delay_reduction_pct": 0.0 if base_delay <= 0 else (base_delay - prop_delay) / base_delay * 100.0,
                "baseline_avg_queue_length": base_queue,
                "proposed_avg_queue_length": prop_queue,
                "queue_reduction_pct": 0.0 if base_queue <= 0 else (base_queue - prop_queue) / base_queue * 100.0,
                "baseline_avg_travel_time": base_travel,
                "proposed_avg_travel_time": prop_travel,
                "travel_time_reduction_pct": 0.0 if base_travel <= 0 else (base_travel - prop_travel) / base_travel * 100.0,
                "baseline_total_throughput": base_throughput,
                "proposed_total_throughput": prop_throughput,
                "throughput_change_pct": 0.0 if base_throughput <= 0 else (prop_throughput - base_throughput) / base_throughput * 100.0,
            })
    return pd.DataFrame(rows)


def write_markdown_report(output_dir: Path, all_runs: pd.DataFrame, by_controller: pd.DataFrame, reductions: pd.DataFrame) -> Path:
    report_path = output_dir / "comparison_report.md"

    lines = []
    lines.append("# Experiment Comparison Report\n")
    lines.append("This report compares baseline controllers against the proposed risk-aware controller.\n")
    lines.append("## Controllers\n")
    lines.append("- `fixed_time`: leaves SUMO default signal plan unchanged.\n")
    lines.append("- `queue_based`: chooses the phase with the largest local queue occupancy.\n")
    lines.append("- `max_pressure`: uses a simplified upstream-downstream queue pressure.\n")
    lines.append("- `risk_aware`: uses congestion, instability, and spillback risks for phase priority.\n")

    lines.append("\n## Mean Summary by Controller\n")
    display_cols = ["scenario", "controller", "n_runs"] + [c for c in REPORT_PRIMARY_KEYS if c in by_controller.columns]
    lines.append(by_controller[display_cols].to_markdown(index=False))
    lines.append("\n")

    if not reductions.empty:
        lines.append("\n## Proposed Risk-aware Improvement vs Baselines\n")
        lines.append(reductions.to_markdown(index=False))
        lines.append("\n")
    else:
        lines.append("\n## Proposed Risk-aware Improvement vs Baselines\n")
        lines.append("No risk-aware run was found, so improvement metrics could not be computed.\n")

    lines.append("\n## Output Files\n")
    lines.append("- `all_runs_summary.csv`: one row per run.\n")
    lines.append("- `mean_by_controller.csv`: average metrics by scenario and controller.\n")
    lines.append("- `risk_reduction_vs_baselines.csv`: risk/performance reduction of risk-aware vs each baseline.\n")

    report_path.write_text("\n".join(lines), encoding="utf-8")
    return report_path


def main():
    args = parse_args()
    plan_path = Path(args.plan)
    plan = load_json(plan_path)

    controllers = args.controllers or plan.get("controllers", DEFAULT_CONTROLLERS)
    repeats = int(args.repeats if args.repeats is not None else plan.get("repeats", 1))
    steps = int(args.steps if args.steps is not None else plan.get("steps", 2000))
    control_interval = int(args.control_interval if args.control_interval is not None else plan.get("control_interval", 5))
    print_interval = int(args.print_interval if args.print_interval is not None else plan.get("print_interval", 0))
    nogui = not args.gui if args.gui else bool(plan.get("nogui", True))
    output_root = Path(plan.get("output_root", "outputs/experiments"))
    scenarios = plan.get("scenarios", [])

    if not scenarios:
        raise ValueError("Experiment plan must contain at least one scenario.")

    print("\n=== Experiment Suite ===")
    print(f"Plan              : {plan_path}")
    print(f"Scenarios         : {[s['name'] for s in scenarios]}")
    print(f"Controllers       : {controllers}")
    print(f"Repeats           : {repeats}")
    print(f"Steps             : {steps}")
    print(f"Control interval  : {control_interval}")
    print(f"Print interval    : {print_interval}")
    print(f"No GUI            : {nogui}")
    print(f"Output root       : {output_root}\n")

    summary_paths: list[Path] = []

    for scenario in scenarios:
        for controller in controllers:
            for run_id in range(1, repeats + 1):
                cmd, _, summary_out = build_run_command(
                    args.python,
                    scenario,
                    controller,
                    run_id,
                    steps,
                    control_interval,
                    print_interval,
                    nogui,
                    output_root,
                )
                run_command(cmd, dry_run=args.dry_run)
                summary_paths.append(summary_out)

    if args.dry_run:
        print("\n[DRY RUN] No outputs generated.")
        return

    all_runs = load_summaries(summary_paths)
    if all_runs.empty:
        print("[WARN] No run summaries were loaded. Check failed SUMO runs above.")
        return

    output_root.mkdir(parents=True, exist_ok=True)
    all_runs_path = output_root / "all_runs_summary.csv"
    by_controller_path = output_root / "mean_by_controller.csv"
    reductions_path = output_root / "risk_reduction_vs_baselines.csv"
    aggregate_json_path = output_root / "aggregate_summary.json"

    by_controller = summarize_by_controller(all_runs)
    reductions = compute_risk_reduction(by_controller)

    all_runs.to_csv(all_runs_path, index=False)
    by_controller.to_csv(by_controller_path, index=False)
    reductions.to_csv(reductions_path, index=False)
    save_json(aggregate_json_path, {
        "all_runs_summary_csv": str(all_runs_path),
        "mean_by_controller_csv": str(by_controller_path),
        "risk_reduction_vs_baselines_csv": str(reductions_path),
        "n_runs": int(len(all_runs)),
    })
    report_path = write_markdown_report(output_root, all_runs, by_controller, reductions)

    print("\n=== Experiment Suite Completed ===")
    print(f"All runs summary          : {all_runs_path}")
    print(f"Mean by controller        : {by_controller_path}")
    print(f"Risk reduction comparison : {reductions_path}")
    print(f"Markdown report           : {report_path}")


if __name__ == "__main__":
    main()
