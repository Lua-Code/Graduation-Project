import os
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


def test_schedule_is_independent_of_pythonhashseed():
    code = (
        "from drsim.simulation.world.loader import load_scenario_with_map as load;"
        "from drsim.simulation.world.hazards.road_damage import generate_road_damage_schedule;"
        f"s, m = load(r'{ROOT / 'scenarios' / 'earthquake_small.json'}',"
        f" r'{ROOT / 'scenarios' / 'maps'}');"
        "print(generate_road_damage_schedule(s, m))"
    )
    outputs = set()
    for hash_seed in ("0", "1", "12345"):
        env = {**os.environ, "PYTHONHASHSEED": hash_seed}
        result = subprocess.run(
            [sys.executable, "-c", code], env=env, capture_output=True, text=True, check=True
        )
        outputs.add(result.stdout)
    assert len(outputs) == 1
