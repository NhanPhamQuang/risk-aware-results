# config/parameters.py
# Central configuration for the graph-based risk-aware digital twin system.

# ---- Simulation ----
DEFAULT_SUMO_CONFIG = "config/simulation.sumocfg"
DEFAULT_NET_FILE = "network/map.net.xml"
DEFAULT_TOTAL_STEPS = 2000
DEFAULT_CONTROL_INTERVAL = 5      # run controller decision every N simulation steps

# ---- Queue estimation ----
# Operational queue length: halting_count * AVERAGE_VEHICLE_SPACE
# This avoids the unit problem of directly dividing "number of stopped vehicles" by road length.
AVERAGE_VEHICLE_SPACE = 7.5       # meters, vehicle length + safety gap

# ---- Risk model ----
JAM_DENSITY = 0.20                # veh/m, equivalent to 200 veh/km
EPSILON_DOWNSTREAM_CONGESTION = 0.30
DELTA_UPSTREAM_INSTABILITY = 0.30

# Component weights for composite risk
WEIGHT_CONGESTION = 1.0
WEIGHT_INSTABILITY = 1.0
WEIGHT_SPILLBACK = 1.0

# ---- Control model ----
LAMBDA_CONGESTION = 1.0
LAMBDA_INSTABILITY = 0.6
LAMBDA_SPILLBACK = 0.8

MIN_GREEN = 20
MAX_GREEN = 60
MIN_SWITCH_INTERVAL = 18
HIGH_RISK_THRESHOLD = 0.80

# ---- Signal timing safety ----
# Dynamic controllers should not jump directly from one green phase to another.
# They first insert a yellow transition. All-red can be enabled later if the SUMO program contains valid all-red phases.
YELLOW_TIME = 3
ALL_RED_TIME = 0

# ---- Evaluation ----
RISK_THRESHOLD = 0.80

# Free-flow delay baseline used for Delay Risk.
# Tune this after running a low-demand / uncongested baseline scenario.
FREE_FLOW_DELAY = 1.0
