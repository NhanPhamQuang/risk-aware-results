# experiments/generate_report_scenarios.py
from __future__ import annotations

import argparse
import json
import os
import shutil
import subprocess
import sys
import xml.etree.ElementTree as ET
from pathlib import Path
from typing import Iterable


SCENARIO_PROFILES = {
    "ideal_traffic": {
        "description": "Low-demand ideal traffic condition used as a stable/reference scenario.",
        "primary_risk": "low_risk_reference",
        "stages": [
            {"begin": 0, "end": 3600, "period": 2.00},
        ],
    },
    "peak_hour_congestion": {
        "description": "Gradual demand increase to create recurrent peak-hour congestion.",
        "primary_risk": "congestion_risk",
        "stages": [
            {"begin": 0, "end": 600, "period": 1.20},
            {"begin": 600, "end": 1200, "period": 0.70},
            {"begin": 1200, "end": 2400, "period": 0.28},
            {"begin": 2400, "end": 3600, "period": 0.45},
        ],
    },
    "incident_capacity_reduction": {
        "description": "High demand with a runtime bottleneck/capacity reduction event.",
        "primary_risk": "spillback_risk",
        "stages": [
            {"begin": 0, "end": 3600, "period": 0.38},
        ],
    },
    "demand_imbalance_flow_fluctuation": {
        "description": "Oscillating demand intensity plus runtime speed disturbance to induce instability.",
        "primary_risk": "instability_risk",
        "stages": [
            {"begin": 0, "end": 600, "period": 0.85},
            {"begin": 600, "end": 900, "period": 0.30},
            {"begin": 900, "end": 1200, "period": 1.00},
            {"begin": 1200, "end": 1500, "period": 0.26},
            {"begin": 1500, "end": 2100, "period": 0.95},
            {"begin": 2100, "end": 2700, "period": 0.34},
            {"begin": 2700, "end": 3600, "period": 0.80},
        ],
    },
}


def run(cmd: list[str], dry_run: bool = False) -> None:
    print("[RUN]", " ".join(cmd))
    if not dry_run:
        subprocess.run(cmd, check=True)


def sumo_tool(tool_name: str) -> str:
    """Resolve SUMO command-line tools such as duarouter."""
    found = shutil.which(tool_name)
    if found:
        return found

    sumo_home = os.environ.get("SUMO_HOME")
    if sumo_home:
        candidate = Path(sumo_home) / "bin" / tool_name
        if os.name == "nt":
            exe_candidate = candidate.with_suffix(".exe")
            if exe_candidate.exists():
                return str(exe_candidate)
        if candidate.exists():
            return str(candidate)

    return tool_name


def random_trips_script() -> str:
    sumo_home = os.environ.get("SUMO_HOME")
    if not sumo_home:
        raise EnvironmentError("SUMO_HOME is not set. Please set SUMO_HOME before generating routes.")

    script = Path(sumo_home) / "tools" / "randomTrips.py"
    if not script.exists():
        raise FileNotFoundError(f"randomTrips.py not found: {script}")
    return str(script)


def generate_stage_trips(
    net_file: str,
    trips_out: Path,
    begin: int,
    end: int,
    period: float,
    seed: int,
    fringe_factor: float,
    dry_run: bool = False,
) -> None:
    cmd = [
        sys.executable,
        random_trips_script(),
        "-n", net_file,
        "-o", str(trips_out),
        "--begin", str(begin),
        "--end", str(end),
        "--period", str(period),
        "--fringe-factor", str(fringe_factor),
        "--seed", str(seed),
        "--validate",
    ]
    run(cmd, dry_run=dry_run)


def merge_trip_files(trip_files: Iterable[Path], merged_out: Path) -> int:
    """Merge staged randomTrips output into one valid SUMO trips file.

    randomTrips.py restarts IDs from 0 for every separate stage file.
    If we simply concatenate the files, duarouter fails with errors such as:
        Error: Another vehicle with the id '0' exists.

    Therefore, every trip/vehicle/flow ID is rewritten with a stage-specific
    prefix before routing. Trips are also sorted by departure time for cleaner
    SUMO/duarouter input.
    """
    root = ET.Element("routes")
    count = 0
    elements = []

    for stage_idx, trip_file in enumerate(trip_files, start=1):
        tree = ET.parse(trip_file)
        source_root = tree.getroot()

        for child in list(source_root):
            if child.tag not in {"trip", "vehicle", "flow"}:
                continue

            old_id = child.attrib.get("id", str(count))
            child.attrib["id"] = f"s{stage_idx}_{old_id}"

            depart_raw = child.attrib.get("depart", child.attrib.get("begin", "0"))
            try:
                depart = float(depart_raw)
            except ValueError:
                depart = 0.0

            elements.append((depart, count, child))
            count += 1

    for _, _, child in sorted(elements, key=lambda item: (item[0], item[1])):
        root.append(child)

    tree = ET.ElementTree(root)
    merged_out.parent.mkdir(parents=True, exist_ok=True)
    tree.write(merged_out, encoding="utf-8", xml_declaration=True)
    return count


def route_trips(net_file: str, trips_file: Path, routes_out: Path, dry_run: bool = False) -> None:
    routes_out.parent.mkdir(parents=True, exist_ok=True)
    cmd = [
        sumo_tool("duarouter"),
        "-n", net_file,
        "--route-files", str(trips_file),
        "-o", str(routes_out),
        "--ignore-errors",
        "--repair",
        "--no-warnings",
    ]
    run(cmd, dry_run=dry_run)


def relative_from_config(path: Path) -> str:
    # Config files are written into config/, so SUMO resolves paths relative to config/.
    return "../" + str(path.as_posix())


def write_sumocfg(config_path: Path, net_file: Path, route_file: Path, begin: int, end: int) -> None:
    config_path.parent.mkdir(parents=True, exist_ok=True)
    xml = f'''<?xml version="1.0" encoding="UTF-8"?>
<configuration>
    <input>
        <net-file value="{relative_from_config(net_file)}"/>
        <route-files value="{relative_from_config(route_file)}"/>
    </input>
    <time>
        <begin value="{begin}"/>
        <end value="{end}"/>
        <step-length value="1"/>
    </time>
    <processing>
        <time-to-teleport value="-1"/>
    </processing>
</configuration>
'''
    config_path.write_text(xml, encoding="utf-8")
    print(f"[WRITE] {config_path}")


def write_experiment_plan(plan_path: Path, duration: int) -> None:
    scenarios = []
    for name, profile in SCENARIO_PROFILES.items():
        scenarios.append({
            "name": name,
            "primary_risk": profile["primary_risk"],
            "config": f"config/{name}.sumocfg",
            "net_file": "network/map.net.xml",
            "scenario_config": f"experiments/scenario_configs/{name}.json",
        })

    plan = {
        "description": "Report-aligned experiment plan for controller comparison.",
        "steps": duration,
        "repeats": 1,
        "control_interval": 5,
        "print_interval": 0,
        "nogui": True,
        "output_root": "outputs/experiments",
        "controllers": ["fixed_time", "queue_based", "max_pressure", "risk_aware"],
        "scenarios": scenarios,
    }
    plan_path.parent.mkdir(parents=True, exist_ok=True)
    plan_path.write_text(json.dumps(plan, indent=2, ensure_ascii=False), encoding="utf-8")
    print(f"[WRITE] {plan_path}")


def generate_scenario(name: str, args) -> None:
    profile = SCENARIO_PROFILES[name]
    temp_dir = Path("outputs/tmp_scenario_generation") / name
    temp_dir.mkdir(parents=True, exist_ok=True)

    stage_trip_files = []
    for i, stage in enumerate(profile["stages"], start=1):
        trips_out = temp_dir / f"{name}_stage_{i}.trips.xml"
        stage_seed = args.seed + i * 17
        generate_stage_trips(
            net_file=args.net_file,
            trips_out=trips_out,
            begin=int(stage["begin"]),
            end=int(stage["end"]),
            period=float(stage["period"]),
            seed=stage_seed,
            fringe_factor=args.fringe_factor,
            dry_run=args.dry_run,
        )
        stage_trip_files.append(trips_out)

    merged_trips = Path("demand") / f"{name}.trips.xml"
    routes_out = Path("demand") / f"{name}.rou.xml"
    config_out = Path("config") / f"{name}.sumocfg"

    if not args.dry_run:
        trip_count = merge_trip_files(stage_trip_files, merged_trips)
        print(f"[MERGE] {trip_count} trips -> {merged_trips}")
        route_trips(args.net_file, merged_trips, routes_out, dry_run=args.dry_run)
        write_sumocfg(config_out, Path(args.net_file), routes_out, begin=0, end=args.duration)


def parse_args():
    parser = argparse.ArgumentParser(description="Generate report-aligned SUMO scenarios.")
    parser.add_argument("--net-file", default="network/map.net.xml", help="SUMO network file")
    parser.add_argument("--duration", type=int, default=3600, help="scenario duration in seconds")
    parser.add_argument("--seed", type=int, default=42, help="base random seed")
    parser.add_argument("--fringe-factor", type=float, default=20.0, help="randomTrips fringe factor")
    parser.add_argument("--scenarios", nargs="+", default=list(SCENARIO_PROFILES), choices=list(SCENARIO_PROFILES), help="scenarios to generate")
    parser.add_argument("--plan-out", default="experiments/experiment_plan.json", help="experiment plan output path")
    parser.add_argument("--dry-run", action="store_true", help="print commands without executing")
    return parser.parse_args()


def main():
    args = parse_args()
    Path("demand").mkdir(exist_ok=True)
    Path("config").mkdir(exist_ok=True)

    for scenario in args.scenarios:
        print(f"\n=== Generating scenario: {scenario} ===")
        generate_scenario(scenario, args)

    if not args.dry_run:
        write_experiment_plan(Path(args.plan_out), duration=args.duration)
        print("\n[DONE] Report-aligned scenarios generated.")
        print("Run experiments with:")
        print("  python experiments/run_experiment_suite.py --plan experiments/experiment_plan.json")


if __name__ == "__main__":
    main()
