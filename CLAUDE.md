# Disaster Response Simulator (drsim)

Graduation project, team of 8. Browser-based 2D disaster response simulator.
MVP: earthquake only. Compares a heuristic dispatcher, an OR-Tools optimizer
and a seeded random-feasible baseline.

## Stack
- Python 3.13, Pydantic v2, FastAPI, PostgreSQL, WebSockets, Docker Compose
- React + Phaser frontend
- pytest, ruff

## Commands (Windows PowerShell)
- `.venv\Scripts\Activate.ps1`
- `python -m pytest`
- `ruff check .` and `ruff format .`
- GitHub Actions runs the checks on PRs

## Layout
- `src/drsim/simulation/`: engine, world/hazards, entities, commands
- `src/drsim/ai/`: strategies, triage, forecasting
- `src/drsim/evaluation/`, `src/drsim/backend/`
- `scenarios/`, `contracts/`, `docs/adr/`
- `tests/`: unit, determinism, integration, contracts

## Rules
- Determinism: same state + commands = same result. No wall-clock effects.
- Fixed tick of 10 simulated seconds. Phase order: integration guide §6, ADR-0003.
- A step processes `state.tick`, then increments it at the end.
- Scheduled-events phase owns everything materialized at load, including road
  damage. `apply_hazards` is for runtime-computed effects only (empty in MVP).
- Incident status is derived, never set independently.
- Routing returns `None` on failure.
- Hand-written `scheduledEvents` in scenario files are rejected.
- Loader validates map + scenario and raises `ScenarioLoadError` with all problems.
- `ruleVersion` stays "mvp-1.0"; `damageRuleVersion` holds the damage
  generator's version (ADR-0004).
- World model: road graph first, spatial grid later.
- ML/RL is optional; the system must work without it.

## Sources of truth
The repo beats handoff notes. Architecture and contracts are in Notion,
tasks are in Jira (KAN).