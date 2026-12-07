import ast
from pathlib import Path

from drsim.ai.optimization.optimizer import OptimizedStrategy, Optimizer, is_acceptable
from drsim.ai.strategies.base import (
    DispatchStrategy,
    IncidentView,
    StrategyContext,
    UnitView,
    VictimView,
)
from drsim.shared.enums import IncidentStatus, UnitStatus, UnitType
from drsim.shared.schemas import Recommendation, RecommendedAssignment, Scalar

FEASIBLE = {("R1", "I1"), ("R2", "I1"), ("R2", "I2")}


class FakeContext:
    """Read-only test context. Counts calls so tests can check nothing changes."""

    def __init__(self, tick: int = 3) -> None:
        self._tick = tick
        self._units = (
            UnitView("R1", "N1", UnitStatus.AVAILABLE, UnitType.AMBULANCE),
            UnitView("R2", "N2", UnitStatus.AVAILABLE, UnitType.AMBULANCE),
        )
        self._incidents = (
            IncidentView("I1", "N3", 5, IncidentStatus.OPEN, 0, UnitType.AMBULANCE),
            IncidentView("I2", "N4", 3, IncidentStatus.OPEN, 1, UnitType.AMBULANCE),
        )

    @property
    def run_id(self) -> str:
        return "RUN1"

    @property
    def tick(self) -> int:
        return self._tick

    def get_units(self) -> tuple[UnitView, ...]:
        return self._units

    def get_incidents(self) -> tuple[IncidentView, ...]:
        return self._incidents

    def get_victims(self) -> tuple[VictimView, ...]:
        return ()

    def get_travel_ticks(self, start_node_id: str, end_node_id: str) -> int | None:
        return 4

    def is_assignment_feasible(self, unit_id: str, incident_id: str) -> bool:
        return (unit_id, incident_id) in FEASIBLE


def make_recommendation(
    recommendation_id: str,
    strategy_id: str,
    pairs: tuple[tuple[str, str], ...],
    run_id: str = "RUN1",
    tick: int = 3,
) -> Recommendation:
    return Recommendation(
        recommendationId=recommendation_id,
        runId=run_id,
        strategyId=strategy_id,
        createdAtTick=tick,
        assignments=tuple(
            RecommendedAssignment(unitId=unit_id, incidentId=incident_id)
            for unit_id, incident_id in pairs
        ),
    )


class FakeBaseline:
    def __init__(self, answer: bool = True) -> None:
        self.answer = answer
        self.calls = 0

    @property
    def strategy_id(self) -> str:
        return "baseline"

    @property
    def strategy_version(self) -> str:
        return "1.0"

    @property
    def strategy_config(self) -> tuple[tuple[str, Scalar], ...]:
        return (("mode", "nearest"),)

    def recommend(self, context: StrategyContext) -> Recommendation | None:
        self.calls += 1
        if not self.answer:
            return None
        return make_recommendation("BASE", self.strategy_id, (("R1", "I1"),), tick=context.tick)


class FakeOptimizer:
    def __init__(self, answer: Recommendation | None) -> None:
        self.answer = answer
        self.seen_baseline: Recommendation | None = None
        self.calls = 0

    @property
    def optimizer_id(self) -> str:
        return "swap_search"

    @property
    def optimizer_version(self) -> str:
        return "0.1"

    @property
    def optimizer_config(self) -> tuple[tuple[str, Scalar], ...]:
        return (("max_iterations", 50),)

    def optimize(
        self,
        context: StrategyContext,
        baseline: Recommendation | None,
    ) -> Recommendation | None:
        self.calls += 1
        self.seen_baseline = baseline
        return self.answer


GOOD = make_recommendation("OPT", "swap_search", (("R2", "I1"),))


# ---------- interface shape ----------
def test_fakes_match_the_protocols():
    optimizer: Optimizer = FakeOptimizer(GOOD)
    strategy: DispatchStrategy = OptimizedStrategy(FakeBaseline(), optimizer)
    assert strategy.strategy_id == "baseline+swap_search"


# ---------- no optimizer configured ----------
def test_without_optimizer_behaves_exactly_like_baseline():
    baseline = FakeBaseline()
    strategy = OptimizedStrategy(baseline)

    result = strategy.recommend(FakeContext())

    assert result == baseline.recommend(FakeContext())
    assert strategy.optimizer is None
    assert strategy.strategy_id == "baseline"
    assert strategy.strategy_version == "1.0"
    assert strategy.strategy_config == (("mode", "nearest"),)


def test_without_optimizer_passes_through_baseline_none():
    assert OptimizedStrategy(FakeBaseline(answer=False)).recommend(FakeContext()) is None


# ---------- optimizer configured ----------
def test_uses_optimizer_answer_when_acceptable():
    optimizer = FakeOptimizer(GOOD)
    result = OptimizedStrategy(FakeBaseline(), optimizer).recommend(FakeContext())

    assert result == GOOD
    assert optimizer.calls == 1


def test_optimizer_receives_baseline_answer_as_starting_point():
    optimizer = FakeOptimizer(GOOD)
    OptimizedStrategy(FakeBaseline(), optimizer).recommend(FakeContext())

    assert optimizer.seen_baseline is not None
    assert optimizer.seen_baseline.recommendationId == "BASE"


def test_optimizer_receives_none_when_baseline_finds_nothing():
    optimizer = FakeOptimizer(GOOD)
    result = OptimizedStrategy(FakeBaseline(answer=False), optimizer).recommend(FakeContext())

    assert optimizer.seen_baseline is None
    assert result == GOOD


def test_combined_identity_and_config():
    strategy = OptimizedStrategy(FakeBaseline(), FakeOptimizer(GOOD))

    assert strategy.strategy_id == "baseline+swap_search"
    assert strategy.strategy_version == "1.0+0.1"
    assert strategy.strategy_config == (
        ("baseline.mode", "nearest"),
        ("optimizer.max_iterations", 50),
    )


# ---------- fallback to baseline ----------
def test_falls_back_when_optimizer_returns_none():
    result = OptimizedStrategy(FakeBaseline(), FakeOptimizer(None)).recommend(FakeContext())
    assert result is not None
    assert result.recommendationId == "BASE"


def test_both_none_returns_none():
    strategy = OptimizedStrategy(FakeBaseline(answer=False), FakeOptimizer(None))
    assert strategy.recommend(FakeContext()) is None


def test_falls_back_on_wrong_run():
    bad = make_recommendation("OPT", "swap_search", (("R2", "I1"),), run_id="OTHER")
    result = OptimizedStrategy(FakeBaseline(), FakeOptimizer(bad)).recommend(FakeContext())
    assert result is not None and result.recommendationId == "BASE"


def test_falls_back_on_wrong_tick():
    bad = make_recommendation("OPT", "swap_search", (("R2", "I1"),), tick=2)
    result = OptimizedStrategy(FakeBaseline(), FakeOptimizer(bad)).recommend(FakeContext())
    assert result is not None and result.recommendationId == "BASE"


def test_falls_back_on_infeasible_assignment():
    bad = make_recommendation("OPT", "swap_search", (("R1", "I2"),))
    result = OptimizedStrategy(FakeBaseline(), FakeOptimizer(bad)).recommend(FakeContext())
    assert result is not None and result.recommendationId == "BASE"


def test_falls_back_when_unit_used_twice():
    bad = make_recommendation("OPT", "swap_search", (("R2", "I1"), ("R2", "I2")))
    result = OptimizedStrategy(FakeBaseline(), FakeOptimizer(bad)).recommend(FakeContext())
    assert result is not None and result.recommendationId == "BASE"


def test_is_acceptable_accepts_multi_assignment():
    good = make_recommendation("OPT", "swap_search", (("R1", "I1"), ("R2", "I2")))
    assert is_acceptable(good, FakeContext())


# ---------- read-only and deterministic ----------
def test_does_not_change_context():
    context = FakeContext()
    units, incidents = context.get_units(), context.get_incidents()

    OptimizedStrategy(FakeBaseline(), FakeOptimizer(GOOD)).recommend(context)

    assert context.get_units() == units
    assert context.get_incidents() == incidents
    assert context.tick == 3


def test_same_input_same_output():
    strategy = OptimizedStrategy(FakeBaseline(), FakeOptimizer(GOOD))
    assert strategy.recommend(FakeContext()) == strategy.recommend(FakeContext())


# ---------- engine stays independent ----------
def test_simulation_never_imports_ai():
    simulation_dir = Path(__file__).resolve().parents[2] / "src" / "drsim" / "simulation"
    offenders = []
    for path in simulation_dir.rglob("*.py"):
        tree = ast.parse(path.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            names: list[str] = []
            if isinstance(node, ast.Import):
                names = [alias.name for alias in node.names]
            elif isinstance(node, ast.ImportFrom) and node.module:
                names = [node.module]
            offenders += [f"{path.name}: {name}" for name in names if name.startswith("drsim.ai")]
    assert offenders == []
