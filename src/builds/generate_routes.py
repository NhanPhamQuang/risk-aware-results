# src/builds/generate_routes.py
import os
import subprocess
from pathlib import Path


def generate(
    net_file: str = "network/map.net.xml",
    trips_file: str = "demand/trips.xml",
    routes_file: str = "demand/routes.rou.xml",
    period: float = 0.5,
    duration: int = 3600,
    fringe_factor: int = 20,
) -> None:
    """
    Generate random trips and routes using SUMO randomTrips.py.

    Smaller period => denser traffic demand.

    Run:
        python -m src.builds.generate_routes
    """
    sumo_home = os.environ.get("SUMO_HOME")
    if not sumo_home:
        raise EnvironmentError("SUMO_HOME is not set. Please set SUMO_HOME before generating routes.")

    Path(trips_file).parent.mkdir(parents=True, exist_ok=True)
    random_trips = os.path.join(sumo_home, "tools", "randomTrips.py")

    cmd = [
        "python",
        random_trips,
        "-n", net_file,
        "-o", trips_file,
        "-r", routes_file,
        "--period", str(period),
        "--end", str(duration),
        "--fringe-factor", str(fringe_factor),
        "--validate",
    ]

    print("[ROUTES] Running:", " ".join(cmd))
    subprocess.run(cmd, check=True)
    print(f"[ROUTES] Trips saved to {trips_file}")
    print(f"[ROUTES] Routes saved to {routes_file}")


if __name__ == "__main__":
    generate()
