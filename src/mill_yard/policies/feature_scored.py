"""Complete feasible assignment-set search using proposal-based state features."""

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


class FeatureScoredPolicy:
    """Search complete feasible assignment sets, including idle choices.

    Reservations build feasible branches only. Each leaf's score uses the same
    original observation and aggregates interacting inventory/delivery benefits.
    Quantity choices are maximal feasible batches in canonical loader order;
    arbitrary continuous batch sizes and future decisions are not searched.
    """

    def __init__(self, parameters=None):
        self.parameters = parameters or FeatureScoredParameters()
        if not isinstance(self.parameters, FeatureScoredParameters):
            raise ValueError("FeatureScoredPolicy requires FeatureScoredParameters")
        self._evaluation = None

    def metadata(self):
        """Persist the exact feature definitions and all effective parameters."""
        return {
            "dispatch_rule": "complete_feasible_sets",
            "candidate_quantities": "maximal_in_canonical_loader_order",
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
        """Find the best generated complete set before committing any live work.

        The result equals scoring every generated set. Two shortcuts skip only sets
        that cannot be returned: tie-break keys are computed only for near-equal
        scores, and sets that merely swap interchangeable loaders (see
        `_interchangeable`) are searched once, in the orientation the tie-break
        prefers.
        """
        specs = {loader.id: loader for loader in context.loaders}
        ids = sorted(i for i in specs if state.loaders[i].assignment is None)
        # twins[k]: loader ids[k] is interchangeable with loader ids[k - 1].
        twins = [
            k > 0 and _interchangeable(specs[ids[k - 1]], specs[ids[k]], state)
            for k in range(len(ids))
        ]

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

        def search(index, trial, chosen):
            if index == len(ids):
                consider(chosen)
                return
            # The interchangeable previous loader's job, or None if it stayed idle.
            previous = None
            if twins[index]:
                if not chosen or chosen[-1].loader_id != ids[index - 1]:
                    # Previous twin idle: "this loader works, it idles" is searched instead.
                    search(index + 1, trial, chosen)
                    return
                previous = chosen[-1]
            search(index + 1, trial, chosen)  # This loader remains idle.
            options = sorted(
                loader_candidates(trial, context, specs[ids[index]]), key=_assignment_key
            )
            for a in options:
                if previous is not None and _swappable(previous, a):
                    continue  # The swapped set is searched and wins the tie-break.
                search(index + 1, _reserved_branch(trial, a), [*chosen, a])

        self._evaluation = ObservationFeatures(
            state, context, self.parameters.features, self.parameters.feature_version
        )
        try:
            search(0, deepcopy(state), [])
        finally:
            self._evaluation = None
        return best

    def wake_levels(self, state, context):
        """Use existing low-inventory crossings when policy wake mode is selected."""
        return {i.id: i.low for i in context.infeeds if i.consumption_rate > 0}
