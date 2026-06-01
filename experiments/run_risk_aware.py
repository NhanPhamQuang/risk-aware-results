# experiments/run_risk_aware.py
# Convenience wrapper.
# Run:
#   python experiments/run_risk_aware.py --nogui --steps 2000

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from main import main

if __name__ == "__main__":
    main()
