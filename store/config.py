from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import yaml

DEFAULT_CONFIG_PATH = Path(__file__).resolve().parent / "scenario.yaml"
VALID_DIFFICULTIES = ("easy", "normal", "hard")


def load_scenario_config(config_path: Path = DEFAULT_CONFIG_PATH) -> dict[str, Any]:
    """Read and validate scenario settings from a YAML file."""
    raw = yaml.safe_load(Path(config_path).read_text(encoding="utf-8")) or {}
    if not isinstance(raw, dict):
        raise ValueError("scenario.yaml must contain a key-value mapping.")

    seed = raw.get("seed", 42)
    if isinstance(seed, bool) or not isinstance(seed, int):
        raise ValueError(f"seed must be an integer, got {seed!r}.")

    difficulty = raw.get("difficulty", "normal")
    if difficulty not in VALID_DIFFICULTIES:
        raise ValueError(
            f"difficulty must be one of {VALID_DIFFICULTIES}, got {difficulty!r}."
        )

    stock_levels = raw.get("stock_levels") or {}
    if not isinstance(stock_levels, dict):
        raise ValueError("stock_levels must be a mapping like {'ITEM-01': 0}.")
    for item_id, qty in stock_levels.items():
        if not isinstance(item_id, str):
            raise ValueError(f"stock_levels key must be a string, got {item_id!r}.")
        if isinstance(qty, bool) or not isinstance(qty, int) or qty < 0:
            raise ValueError(
                f"stock_levels[{item_id!r}] must be a non-negative integer, got {qty!r}."
            )

    fault_mix = raw.get("fault_mix") or {}
    if not isinstance(fault_mix, dict):
        raise ValueError("fault_mix must be a mapping of fault names to true/false.")
    for name, enabled in fault_mix.items():
        if not isinstance(enabled, bool):
            raise ValueError(f"fault_mix[{name!r}] must be true or false, got {enabled!r}.")

    return {
        "seed": seed,
        "difficulty": difficulty,
        "stock_levels": dict(stock_levels),
        "fault_mix": dict(fault_mix),
    }


def _fault_enabled(fault_type: str, fault_mix: dict[str, bool]) -> bool:
    if fault_type in fault_mix:
        return fault_mix[fault_type]
    if fault_type == "timeout" and "api_timeout" in fault_mix:
        return fault_mix["api_timeout"]
    return True


def apply_scenario_config(
    task: dict[str, Any], config: dict[str, Any]
) -> dict[str, Any]:
    """Return a copy of task with YAML settings applied."""
    scenario = dict(task)
    scenario["seed"] = config["seed"]
    scenario["difficulty"] = config["difficulty"]
    scenario["stock_overrides"] = dict(config["stock_levels"])

    if config["difficulty"] == "easy":
        scenario["faults"] = []
    else:
        faults = [
            dict(f)
            for f in task.get("faults", [])
            if _fault_enabled(f.get("type", ""), config["fault_mix"])
        ]
        # In hard mode, add one deterministic timeout before check_stock if none exists.
        if (
            config["difficulty"] == "hard"
            and config["fault_mix"].get("api_timeout", True)
            and not any(f.get("type") in ("api_timeout", "timeout") for f in faults)
        ):
            faults.append(
                {
                    "fault_id": "CFG_HARD_TIMEOUT",
                    "type": "api_timeout",
                    "trigger_tool": "check_stock",
                    "trigger_occurrence": 1,
                    "timing": "before_execution",
                    "match_inputs": {},
                    "parameters": {"error": "Request timed out"},
                }
            )
        scenario["faults"] = faults

    return scenario


if __name__ == "__main__":
    cfg = load_scenario_config()
    task_path = (
        Path(__file__).resolve().parent.parent
        / "tasks"
        / "practice"
        / "p05_damaged_item_faults.json"
    )
    task = json.loads(task_path.read_text(encoding="utf-8"))
    scenario = apply_scenario_config(task, cfg)
    print("Config:", json.dumps(cfg, indent=2))
    print(
        "Applied to p05:",
        json.dumps(
            {
                "seed": scenario["seed"],
                "difficulty": scenario["difficulty"],
                "stock_overrides": scenario["stock_overrides"],
                "fault_types": [f.get("type") for f in scenario["faults"]],
            },
            indent=2,
        ),
    )