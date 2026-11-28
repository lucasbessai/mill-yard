"""Map optimizer design vectors onto a policy's runtime parameters.

A parameter space is independent of solvers and of scenarios. Two kinds exist:

- ``FeatureWeightSpace`` (weight_space.py): feature-scored simplex weights via
  stick breaking; every design is a valid policy.
- ``FieldSpace``: bounded numeric fields of any frozen parameter dataclass,
  including nested fields by dotted name (``features.wait_reference``). The
  parameter class's own validation still applies; a design it rejects is an
  infeasible design, reported through one binary constraint.
"""

from collections.abc import Mapping
from dataclasses import fields, is_dataclass, replace
from math import isfinite
from types import MappingProxyType
from typing import Protocol

from mill_yard.optimization.problem import DesignVariable


class ParameterSpace(Protocol):
    """Design variables around base parameters, and the decoding back to them."""

    @property
    def constraint_count(self) -> int: ...

    def variables(self, base) -> tuple[DesignVariable, ...]: ...

    def decode(self, x, base):
        """Return runtime parameters, or raise ValueError for an invalid design."""
        ...

    def describe(self, x, base) -> dict: ...

    def metadata(self) -> dict: ...


def _get(obj, path):
    for name in path.split("."):
        obj = getattr(obj, name)
    return obj


def _set(obj, path, value):
    head, _, rest = path.partition(".")
    return replace(obj, **{head: _set(getattr(obj, head), rest, value) if rest else value})


class FieldSpace:
    """Optimize named numeric fields within explicit bounds; others stay at base."""

    constraint_count = 1

    def __init__(self, bounds: Mapping[str, tuple[float, float]]):
        if not bounds:
            raise ValueError("parameter_bounds must name at least one field")
        clean = {}
        for name, pair in bounds.items():
            lower, upper = (float(v) for v in pair)
            if not (isfinite(lower) and isfinite(upper) and lower < upper):
                raise ValueError(f"Bounds for {name} must be finite and increasing")
            clean[name] = (lower, upper)
        self.bounds = MappingProxyType(clean)

    def _check(self, base):
        for name in self.bounds:
            try:
                value = _get(base, name)
            except AttributeError:
                raise ValueError(
                    f"{type(base).__name__} has no field {name}; "
                    f"numeric fields: {', '.join(numeric_fields(base))}"
                ) from None
            if isinstance(value, bool) or not isinstance(value, (int, float)):
                raise ValueError(f"Field {name} is not numeric")

    def variables(self, base):
        if not is_dataclass(base):
            raise ValueError("FieldSpace needs dataclass parameters")
        self._check(base)
        return tuple(
            DesignVariable(name, lower, upper, float(_get(base, name)))
            for name, (lower, upper) in self.bounds.items()
        )

    def decode(self, x, base):
        for name, value in zip(self.bounds, x, strict=True):
            base = _set(base, name, round(value) if type(_get(base, name)) is int else value)
        return base

    def describe(self, x, base):
        return {"parameters": dict(zip(self.bounds, (float(v) for v in x), strict=True))}

    def metadata(self):
        return {"type": "fields", "bounds": {k: list(v) for k, v in self.bounds.items()}}


def numeric_fields(parameters) -> tuple[str, ...]:
    """List dotted names of every numeric field, for documentation and errors."""
    names = []
    for item in fields(parameters):
        value = getattr(parameters, item.name)
        if is_dataclass(value):
            names.extend(f"{item.name}.{sub}" for sub in numeric_fields(value))
        elif isinstance(value, (int, float)) and not isinstance(value, bool):
            names.append(item.name)
    return tuple(names)
