"""Run OMADS 2612.1 on any Problem.

The adapter passes the problem's own bounds with ``scaling: 1``. OMADS 2612
polls in units of ``(ub - lb) / scaling`` per variable, so ``psize_init`` and
``tol`` are fractions of each variable's range, as in the other solvers.
Constraints are passed with an explicit barrier type each (``EB`` or ``PB``,
see ``constraint_barriers``), as the course notebooks do.

OMADS still changes process-wide state: it reconfigures root logging (and
leaves its log file open, which locks it on Windows), resets warning filters,
and seeds NumPy's global RNG. The adapter restores all of these after each run.
"""

import logging
import warnings
from contextlib import redirect_stdout
from io import StringIO
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Lock

import numpy as np

from mill_yard.optimization.problem import BudgetExhausted, constraint_barriers
from mill_yard.optimization.solve import SolverOutcome

_lock = Lock()
_CRITERION = "Termination criterion hit:"


def _close_new_handlers(named_before):
    """Close handlers OMADS opened (its log file stays locked on Windows otherwise)."""
    for handler in logging.getLogger().handlers:
        handler.close()
    for name, logger in logging.root.manager.loggerDict.items():
        for handler in list(getattr(logger, "handlers", ())):
            if handler not in named_before.get(name, ()):
                handler.close()
                logger.removeHandler(handler)


def _stop_codes(log_path: Path) -> list[str]:
    """Termination messages in the order OMADS logged them."""
    if not log_path.exists():
        return []
    return [
        line.split(_CRITERION, 1)[1].strip()
        for line in log_path.read_text(encoding="utf-8").splitlines()
        if _CRITERION in line
    ]


def run(cached, settings, log) -> SolverOutcome:
    """Run the poll step alone, or full MADS with Latin hypercube search."""
    options = settings.omads
    problem = cached.problem
    variables = problem.variables
    barriers = list(constraint_barriers(problem)) or ["EB"]  # Matches blackbox's [0.0].

    def blackbox(x):
        return cached.blackbox(tuple(float(value) for value in x))

    log(f"Running OMADS ({'search + poll' if options.full_mads else 'poll'})")
    with _lock, TemporaryDirectory(prefix="mill-yard-omads-") as directory:
        data = {
            "evaluator": {"blackbox": blackbox},
            "param": {
                "baseline": list(cached.best_x),
                "lb": [v.lower for v in variables],
                "ub": [v.upper for v in variables],
                "var_names": [v.name for v in variables],
                "scaling": 1.0,  # Steps are fractions of each range.
                "constraints_type": barriers,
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
                "store_cache": True,  # MADS needs it for frame centres (still in 2612.1).
                "check_cache": True,
                "parallel_mode": False,
                "display": False,
            },
        }
        if options.full_mads:
            data["search"] = {"type": "sampling", "s_method": "LH", "ns": options.search_samples}
        # OMADS replaces the root logger's handlers with its own file handler; give it
        # a throwaway list and restore the caller's afterwards.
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
            _close_new_handlers(named)
            root.handlers = handlers
            root.setLevel(level)
            np.random.set_state(rng_state)  # noqa: NPY002
        codes = _stop_codes(Path(directory) / "OMADS.log")
    iterations = None if output is None else int(output["niterations"])
    # OMADS 2612 ends its log with one stop code. The poll step also logs "budget
    # is exhausted" on every exit, so only the last line counts.
    final = codes[-1].rstrip(".") if codes else ""
    if (cached.remaining is not None and cached.remaining <= 0) or final == "MAX_BB_EVAL_REACHED":
        return SolverOutcome("evaluation_budget", "Evaluation budget exhausted.", iterations)
    if final == "MIN_MESH_REACHED":
        return SolverOutcome("mesh_tolerance", "Mesh size reached the tolerance.", iterations)
    return SolverOutcome("solver_stop", final or "OMADS stopped.", iterations)
