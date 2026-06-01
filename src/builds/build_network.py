# src/builds/build_network.py
import os
import subprocess
from pathlib import Path


def build(
    osm_file: str = "data/map.osm",
    output_net: str = "network/map.net.xml",
) -> None:
    """
    Build SUMO network from OSM.

    Run:
        python -m src.builds.build_network
    """
    Path(output_net).parent.mkdir(parents=True, exist_ok=True)

    cmd = [
        "netconvert",
        "--osm-files", osm_file,
        "-o", output_net,
        "--geometry.remove",
        "--ramps.guess",
        "--junctions.join",
        "--tls.guess-signals",
        "--tls.discard-simple",
        "--tls.join",
        "--no-turnarounds", "true",
        "--remove-edges.by-type", "highway.service,highway.residential,highway.footway,highway.path",
        "--keep-edges.by-vclass", "passenger",
    ]

    print("[BUILD] Running:", " ".join(cmd))
    subprocess.run(cmd, check=True)
    print(f"[BUILD] Network saved to {output_net}")


if __name__ == "__main__":
    build()
