# experiments/generate_ideal_traffic.py
from __future__ import annotations

import argparse
import os
import subprocess
import sys
from pathlib import Path


def write_sumocfg(config_path: Path, net_file: Path, route_file: Path, duration: int) -> None:
    config_path.parent.mkdir(parents=True, exist_ok=True)
    xml = f'''<?xml version="1.0" encoding="UTF-8"?>
<configuration>
    <input>
        <net-file value="../{net_file.as_posix()}"/>
        <route-files value="../{route_file.as_posix()}"/>
    </input>
    <time>
        <begin value="0"/>
        <end value="{duration}"/>
        <step-length value="1"/>
    </time>
    <processing>
        <time-to-teleport value="-1"/>
    </processing>
</configuration>
'''
    config_path.write_text(xml, encoding="utf-8")
    print(f"[WRITE] {config_path}")


def generate(period: float = 2.0, duration: int = 3600, net_file: str = "network/map.net.xml") -> None:
    """
    Generate the ideal low-demand traffic scenario.

    This mirrors the simple route-generation logic used in early experiments,
    but writes scenario-specific files so it can be compared against other
    report scenarios without overwriting demand/routes.rou.xml.
    """
    sumo_home = os.environ.get("SUMO_HOME")
    if not sumo_home:
        raise EnvironmentError("SUMO_HOME not set")

    random_trips = os.path.join(sumo_home, "tools", "randomTrips.py")

    trips_file = Path("demand/ideal_traffic.trips.xml")
    routes_file = Path("demand/ideal_traffic.rou.xml")
    config_file = Path("config/ideal_traffic.sumocfg")
    trips_file.parent.mkdir(parents=True, exist_ok=True)

    cmd = [
        sys.executable,
        random_trips,
        "-n", net_file,
        "-o", str(trips_file),
        "-r", str(routes_file),
        "--period", str(period),
        "--end", str(duration),
        "--fringe-factor", "20",
        "--validate",
    ]

    print(f"🚗 Generating ideal traffic with period = {period}")
    subprocess.run(cmd, check=True)
    write_sumocfg(config_file, Path(net_file), routes_file, duration=duration)


def parse_args():
    parser = argparse.ArgumentParser(description="Generate ideal low-demand traffic scenario.")
    parser.add_argument("--period", type=float, default=2.0)
    parser.add_argument("--duration", type=int, default=3600)
    parser.add_argument("--net-file", default="network/map.net.xml")
    return parser.parse_args()


if __name__ == "__main__":
    args = parse_args()
    generate(period=args.period, duration=args.duration, net_file=args.net_file)
