
# Nearest-Suitable-Unit Heuristic

Jira: KAN-39

## Strategy
ID: nearest_suitable
Version: 1.0

## Algorithm
1. Rank incidents by highest priority first.
2. If priorities are equal, use earlier creation tick.
3. If still equal, use incident ID.
4. Consider units passing the shared feasibility validator.
5. Select the unit with the shortest road travel time.
6. Break equal travel-time ties using unit ID.
7. Do not recommend the same unit twice in one plan.
8. Return a Recommendation, or None if no feasible assignment exists.

## Constraints
- Uses the shared routing and feasibility interfaces.
- Does not modify simulation state.
- Does not perform routine reassignment.
- Does not access hidden future events.

## Dependencies
- StrategyContext
- Shared Dispatch validator
- Shared road router

## Status
Provisional baseline. Tie-breaking and integration
details require team confirmation.
Freeze version 1.0 after tests and review.
