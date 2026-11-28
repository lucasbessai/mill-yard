"""Run OMADS 2610 on a unit-cube view of any Problem.

OMADS ignores per-variable scaling in this version, so the adapter maps every
variable to [0, 1]: ``psize_init`` and ``tol`` are then fractions of each range.
OMADS changes process-wide logging, warning filters, and NumPy's global RNG and
leaves its log file open; the adapter restores and closes them after each run.
"""

import logging
import warnings
from contextlib import redirect_stdout
from io import StringIO
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Lock

import numpy as np

from mill_yard.optimization.problem import BudgetExhausted, from_unit, to_unit
from mill_yard.optimization.solve import SolverOutcome

_lock = Lock()


def _close_new_handlers(root, root_before, named_before):
    """Close handlers OMADS opened (its log file stays locked on Windows otherwise)."""
    for handler in root.handlers:
        if handler not in root_before:
            handler.close()
    for name, logger in logging.root.manager.loggerDict.items():
        for handler in list(getattr(logger, "handlers", ())):
            if handler not in named_before.get(name, ()):
                handler.close()
                logger.removeHandler(handler)


def run(cached, settings, log) -> SolverOutcome:
    """Run the poll step alone, or full MADS with Latin hypercube search."""
    options = settings.omads
    variables = cached.problem.variables
    start_x = cached.best_x
    start_u = to_unit(variables, start_x)

    def blackbox(u):
        # Reuse the exact start vector so float round trips cannot spend budget.
        u = tuple(float(value) for value in u)
        return cached.blackbox(start_x if u == start_u else from_unit(variables, u))

    log(f"Running OMADS ({'search + poll' if options.full_mads else 'poll'})")
    with _lock, TemporaryDirectory(prefix="mill-yard-omads-") as directory:
        data = {
            "evaluator": {"blackbox": blackbox},
            "param": {
                "baseline": list(start_u),
                "lb": [0.0] * len(variables),
                "ub": [1.0] * len(variables),
                "var_names": [v.name for v in variables],
                # OMADS 2610 mesh projection tests for the full enum name.
                "var_type": ["REAL"] * len(variables),
                "mesh_type": "ORTHO",
                "scaling": 1.0,
                "post_dir": directory,
            },
            "options": {
                "seed": settings.seed,
                "budget": settings.budget,
                "psize_init": options.psize_init,
                "tol": options.tol,
                "direction_type": options.direction_type,
                "rich_direction": options.rich_direction,
                "opportunistic": options.opportunistic,
                "store_cache": True,  # Required in 2610 for frame centres.
                "check_cache": True,
                "parallel_mode": False,
                "display": False,
            },
        }
        if options.full_mads:
            data["search"] = {"type": "sampling", "s_method": "LH", "ns": options.search_samples}
        # OMADS reconfigures root logging with force=True, which would close the
        # caller's handlers, so give it a throwaway list and restore the original.
        root = logging.getLogger()
        handlers, level = root.handlers[:], root.level
        named = {
            name: list(getattr(logger, "handlers", ()))
            for name, logger in logging.root.manager.loggerDict.items()
        }
        rng_state = np.random.get_state()  # noqa: NPY002
        output = None
        try:
            root.handlers = [logging.NullHandler()]
            with warnings.catch_warnings(), redirect_stdout(StringIO()):
                from OMADS import mads, poll

                output, *_ = (mads if options.full_mads else poll).main(data)
        except BudgetExhausted:
            pass
        finally:
            _close_new_handlers(root, [], named)
            root.handlers = handlers
            root.setLevel(level)
            np.random.set_state(rng_state)  # noqa: NPY002
        log_path = Path(directory) / "OMADS.log"
        messages = [
            line.split("Termination criterion hit:", 1)[1].strip()
            for line in (
                log_path.read_text(encoding="utf-8") if log_path.exists() else ""
            ).splitlines()
            if "Termination criterion hit:" in line
        ]
    iterations = None if output is None else int(output["niterations"])
    # The 2610 poll step logs "budget exhausted" even when the mesh converged, and
    # its nbb_evals is unreliable, so the cache decides whether the budget ran out.
    if cached.remaining is not None and cached.remaining <= 0:
        return SolverOutcome("evaluation_budget", "Evaluation budget exhausted.", iterations)
    if not options.full_mads or any("minimum threshold" in m for m in messages):
        return SolverOutcome("mesh_tolerance", "Mesh size reached the tolerance.", iterations)
    return SolverOutcome("solver_stop", " ".join(messages) or "OMADS stopped.", iterations)
