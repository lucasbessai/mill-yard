"""Feasible assignment-set search using proposal-based state features.

The default search scores every generated set (exhaustive). Two approximate
searches trade decision quality for speed when fleets grow:

- ``sequential``: greedy best improvement. Repeatedly add the single
  (loader, job) pair that raises the joint score most, until none does.
- ``beam``: the exhaustive search's loader-by-loader tree, keeping only the
  ``beam_width`` best partial sets (scored with later loaders idle) per level.
  A width at least the number of generated sets returns the exhaustive choice.
"""

from copy import deepcopy
from dataclasses import asdict, dataclass, field
from math import fsum

from mill_yard.model.feasibility import EPS, loader_candidates
from mill_yard.model.timing import route
from mill_yard.policies.features import (
    FeatureParameters,
    FeatureWeights,
    ObservationFeatures,
    aggregate_features,
    extract_features,
)

SEARCH_METHODS = ("exhaustive", "sequential", "beam")
DISPATCH_RULES = {
    "exhaustive": "complete_feasible_sets",
    "sequential": "greedy_best_improvement",
    "beam": "beam_search_over_loaders",
}


def _copy(obj):
    """Shallow-copy a plain (non-slots) dataclass; `copy.copy` without its generic dispatch."""
    new = object.__new__(type(obj))
    new.__dict__.update(obj.__dict__)
    return new


def _reserved_branch(state, assignment):
    """Reserve a candidate's material just generated on the parent; copy only changed fields.

    The loader's own assignment is not recorded: the search generates candidates one
    loader at a time with `loader_candidates`, which reads material reservations only.
    Candidate generation has already checked feasibility. Engine validation still
    checks the returned complete set before committing any live reservations.
    """
    a = assignment
    trial = _copy(state)
    if a.source_kind == "truck":
        trial.trucks = dict(state.trucks)
        trial.trucks[a.source_id] = _copy(state.trucks[a.source_id])
        trial.trucks[a.source_id].reserved_quantity += a.quantity
    else:
        trial.piles = dict(state.piles)
        trial.piles[a.source_id] = _copy(state.piles[a.source_id])
        trial.piles[a.source_id].reserved_outgoing += a.quantity
    if a.destination_kind == "pile":
        trial.piles = dict(state.piles)
        trial.piles[a.destination_id] = _copy(state.piles[a.destination_id])
        trial.piles[a.destination_id].reserved_incoming += a.quantity
    else:
        trial.infeeds = dict(state.infeeds)
        trial.infeeds[a.destination_id] = _copy(state.infeeds[a.destination_id])
        trial.infeeds[a.destination_id].reserved_incoming += a.quantity
    return trial


def _assignment_key(a):
    return (
        a.loader_id,
        a.source_kind,
        a.source_id,
        a.destination_kind,
        a.destination_id,
        a.quantity,
    )


def _interchangeable(first, second, state):
    """Whether two idle loaders score identically on every job they could swap.

    Features and timing read a loader's capacity, speed, handling rates, and current
    location only; the loader ID enters nothing but the tie-break.
    """
    return (
        first.capacity == second.capacity
        and first.speed == second.speed
        and first.pickup_rate == second.pickup_rate
        and first.deposit_rate == second.deposit_rate
        and state.loaders[first.id].location == state.loaders[second.id].location
    )


def _swappable(previous, a):
    """Whether set {previous twin: previous, this loader: a} has a preferred swapped twin.

    With no shared source or destination, each job's maximal quantity is unchanged
    by the other, so swapping the two loaders gives another generated set with the
    same reservations (later loaders see the same state) and exactly the same score.
    Its sorted tie key is smaller when the earlier loader takes the smaller job.
    """
    return (
        (a.source_kind, a.source_id) != (previous.source_kind, previous.source_id)
        and (a.destination_kind, a.destination_id)
        != (previous.destination_kind, previous.destination_id)
        and _assignment_key(a)[1:] < _assignment_key(previous)[1:]
    )


@dataclass(frozen=True)
class FeatureScoredParameters:
    """Separate optimized weights from fixed, scenario-dependent feature choices."""

    weights: FeatureWeights = field(default_factory=FeatureWeights)
    features: FeatureParameters = field(default_factory=FeatureParameters)
    feature_version: int = 4
    search: str = "exhaustive"
    beam_width: int = 8

    def __post_init__(self):
        if not isinstance(self.weights, FeatureWeights) or not isinstance(
            self.features, FeatureParameters
        ):
            raise ValueError("Expected FeatureWeights and FeatureParameters instances")
        if type(self.feature_version) is not int or self.feature_version not in (2, 3, 4):
            raise ValueError(
                "feature_version must be 2 (legacy), 3 (local backlog), or 4 (area wait)"
            )
        if self.feature_version == 2 and self.weights.bay_release != 0:
            raise ValueError("Legacy feature_version 2 requires bay_release weight zero")
        if self.search not in SEARCH_METHODS:
            raise ValueError(f"search must be one of {', '.join(SEARCH_METHODS)}")
        if type(self.beam_width) is not int or self.beam_width < 1:
            raise ValueError("beam_width must be a positive integer")


class FeatureScoredPolicy:
    """Search feasible assignment sets, including idle choices.

    Reservations build feasible branches only. Each set's score uses the same
    original observation and aggregates interacting inventory/delivery benefits.
    Quantity choices are maximal feasible batches given earlier choices;
    arbitrary continuous batch sizes and future decisions are not searched.
    ``parameters.search`` selects exhaustive, sequential, or beam search.
    """

    def __init__(self, parameters=None):
        self.parameters = parameters or FeatureScoredParameters()
        if not isinstance(self.parameters, FeatureScoredParameters):
            raise ValueError("FeatureScoredPolicy requires FeatureScoredParameters")
        self._evaluation = None

    def metadata(self):
        """Persist the exact feature definitions and all effective parameters."""
        return {
            "dispatch_rule": DISPATCH_RULES[self.parameters.search],
            "candidate_quantities": "maximal_given_earlier_choices"
            if self.parameters.search == "sequential"
            else "maximal_in_canonical_loader_order",
            **asdict(self.parameters),
        }

    def features(self, assignment, state, context):
        """Expose one pair's features for inspection or policy optimization."""
        return extract_features(
            assignment,
            state,
            context,
            self.parameters.features,
            feature_version=self.parameters.feature_version,
        )

    def score(self, assignment, state, context):
        """Return the configured four- or five-feature score for a feasible pair."""
        return self.features(assignment, state, context).score(self.parameters.weights)

    def joint_features(self, assignments, state, context):
        """Return order-independent feature totals for a feasible assignment set."""
        if (
            self._evaluation is not None
            and self._evaluation.state is state
            and self._evaluation.context is context
        ):
            return self._evaluation.joint(assignments)
        return aggregate_features(
            assignments,
            state,
            context,
            self.parameters.features,
            feature_version=self.parameters.feature_version,
        )

    def score_joint(self, assignments, state, context):
        """Score combined effects without claiming the same benefit twice."""
        values = self.joint_features(assignments, state, context)
        weights = self.parameters.weights
        return (
            weights.truck * values["truck"]
            + weights.mill * values["mill"]
            + weights.inventory * values["inventory"]
            - weights.cost * values["cost"]
            + weights.bay_release * values["bay_release"]
        )

    def choose(self, state, context):
        """Find the best set the selected search reaches before committing any work.

        Exhaustive search equals scoring every generated set. Two shortcuts skip
        only sets that cannot be returned: tie-break keys are computed only for
        near-equal scores, and sets that merely swap interchangeable loaders (see
        `_interchangeable`) are searched once, in the orientation the tie-break
        prefers. Every search breaks ties the same way.
        """
        specs = {loader.id: loader for loader in context.loaders}
        ids = sorted(i for i in specs if state.loaders[i].assignment is None)

        def tie_key(assignments):
            distances = []
            for a in assignments:
                source, destination = route(a, state, context)
                distances.append(
                    state.loaders[a.loader_id].location.distance_to(source)
                    + source.distance_to(destination)
                )
            return (
                fsum(distances),
                len(assignments),
                tuple(sorted(map(_assignment_key, assignments))),
            )

        self._evaluation = ObservationFeatures(
            state, context, self.parameters.features, self.parameters.feature_version
        )
        try:
            search = self.parameters.search
            if search == "sequential":
                return self._sequential(state, context, specs, ids, tie_key)
            return self._tree(state, context, specs, ids, tie_key, search == "beam")
        finally:
            self._evaluation = None

    def _tree(self, state, context, specs, ids, tie_key, beam):
        """Loader-by-loader tree search: depth-first (exhaustive) or beam."""
        # twins[k]: loader ids[k] is interchangeable with loader ids[k - 1].
        twins = [
            k > 0 and _interchangeable(specs[ids[k - 1]], specs[ids[k]], state)
            for k in range(len(ids))
        ]
        # best_tie is computed lazily: only a near-equal score needs the tie-break.
        best, best_score, best_tie = [], 0.0, (0.0, 0, ())

        def consider(chosen):
            nonlocal best, best_score, best_tie
            value = self.score_joint(chosen, state, context)
            if value > best_score + EPS:
                best, best_score, best_tie = list(chosen), value, None
            elif abs(value - best_score) <= EPS:
                if best_tie is None:
                    best_tie = tie_key(best)
                key = tie_key(chosen)
                if key < best_tie:
                    best, best_score, best_tie = list(chosen), value, key

        def children(index, trial, chosen):
            """This loader's branches: idle first, then each candidate job."""
            # The interchangeable previous loader's job, or None if it stayed idle.
            previous = None
            if twins[index]:
                if not chosen or chosen[-1].loader_id != ids[index - 1]:
                    # Previous twin idle: "this loader works, it idles" is searched instead.
                    yield trial, chosen
                    return
                previous = chosen[-1]
            yield trial, chosen  # This loader remains idle.
            options = sorted(
                loader_candidates(trial, context, specs[ids[index]]), key=_assignment_key
            )
            for a in options:
                if previous is not None and _swappable(previous, a):
                    continue  # The swapped set is searched and wins the tie-break.
                yield _reserved_branch(trial, a), [*chosen, a]

        if not beam:

            def search(index, trial, chosen):
                if index == len(ids):
                    consider(chosen)
                    return
                for branch, extended in children(index, trial, chosen):
                    search(index + 1, branch, extended)

            search(0, deepcopy(state), [])
            return best

        level = [(deepcopy(state), [])]
        for index in range(len(ids)):
            expanded = [
                child for trial, chosen in level for child in children(index, trial, chosen)
            ]
            if index < len(ids) - 1 and len(expanded) > self.parameters.beam_width:
                # Partial sets are scored with the remaining loaders idle.
                expanded.sort(
                    key=lambda child: (
                        -self.score_joint(child[1], state, context),
                        tie_key(child[1]),
                    )
                )
                expanded = expanded[: self.parameters.beam_width]
            level = expanded
        for _, chosen in level:
            consider(chosen)
        return best

    def _sequential(self, state, context, specs, ids, tie_key):
        """Greedy best improvement: add the best single job until none helps."""
        chosen, current, trial = [], 0.0, deepcopy(state)
        remaining = list(ids)
        while remaining:
            step, step_score, step_tie = None, current, None
            for loader_id in remaining:
                for a in loader_candidates(trial, context, specs[loader_id]):
                    extended = [*chosen, a]
                    value = self.score_joint(extended, state, context)
                    if value > step_score + EPS:
                        step, step_score, step_tie = a, value, None
                    elif step is not None and abs(value - step_score) <= EPS:
                        if step_tie is None:
                            step_tie = tie_key([*chosen, step])
                        key = tie_key(extended)
                        if key < step_tie:
                            step, step_score, step_tie = a, value, key
            if step is None:
                break
            chosen.append(step)
            current = step_score
            trial = _reserved_branch(trial, step)
            remaining.remove(step.loader_id)
        return chosen

    def wake_levels(self, state, context):
        """Use existing low-inventory crossings when policy wake mode is selected."""
        return {i.id: i.low for i in context.infeeds if i.consumption_rate > 0}
