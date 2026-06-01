# src/physical/environment.py
import os
import traci


class SumoEnvironment:
    """
    Physical/Data Layer.

    This class only controls SUMO execution:
    - start simulation
    - advance one simulation step
    - get simulation time
    - close simulation

    Data extraction is intentionally separated into physical/sensors.py.
    """

    def __init__(self, config_path: str, use_gui: bool = True, extra_args: list[str] | None = None):
        self.config_path = config_path
        self.use_gui = use_gui
        self.extra_args = extra_args or []
        self.started = False

    def start(self) -> None:
        binary = os.environ.get("SUMO_BINARY")
        if not binary:
            binary = "sumo-gui" if self.use_gui else "sumo"

        cmd = [
            binary,
            "-c", self.config_path,
            "--start",
            "--quit-on-end",
        ] + self.extra_args

        print("[SUMO] Starting:", " ".join(cmd))
        traci.start(cmd)
        self.started = True

    def step(self) -> None:
        traci.simulationStep()

    def get_time(self) -> float:
        return float(traci.simulation.getTime())

    def has_pending_vehicles(self) -> bool:
        return traci.simulation.getMinExpectedNumber() > 0

    def close(self) -> None:
        if self.started:
            traci.close()
            self.started = False
            print("[SUMO] Closed")
