"""scipy's milp with a time limit that always holds.

HiGHS looks at the clock only between its steps, and one step can last minutes on a large program. Large programs
therefore run in a process of their own, which is stopped shortly after the limit.
"""

from __future__ import annotations

import pickle
import subprocess
import sys
from types import SimpleNamespace

from scipy.optimize import Bounds, LinearConstraint, milp

SMALL = 8000  # variables; below this the start of a process would cost more than it saves
GRACE_S = 3.0


def _run(cost, a, lo, hi, limit_s: float) -> SimpleNamespace:
    """All variables are 0 or 1."""
    res = milp(
        cost,
        integrality=[1] * len(cost),
        bounds=Bounds(0, 1),
        constraints=LinearConstraint(a, lo, hi),
        options={"time_limit": limit_s, "mip_rel_gap": 0.0},
    )
    return SimpleNamespace(status=res.status, x=res.x)


def solve_binary(cost, a, lo, hi, limit_s: float) -> SimpleNamespace:
    if len(cost) < SMALL:
        return _run(cost, a, lo, hi, limit_s)
    try:
        done = subprocess.run(
            [sys.executable, "-m", "app.swarm.bounded_milp"],
            input=pickle.dumps((cost, a, lo, hi, limit_s)),
            stdout=subprocess.PIPE,
            timeout=limit_s + GRACE_S,
            check=True,
        )
    except subprocess.TimeoutExpired:
        return SimpleNamespace(status=1, x=None)
    return pickle.loads(done.stdout)  # noqa: S301 (written by our own child process)


if __name__ == "__main__":
    answer = _run(*pickle.load(sys.stdin.buffer))  # noqa: S301 (written by our own parent process)
    sys.stdout.buffer.write(pickle.dumps(answer))
