"""Performance budget from CONTRIBUTING.md: a 200x200 grid in under 2 seconds."""

import subprocess
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
BUDGET = 2.0
SIZE = 200

SCRIPT = """
import random
from gridpaths.paths import {fn}
rng = random.Random(7)
grid = [[-1 if rng.random() < 0.1 else rng.randint(0, 9) for _ in range({size})] for _ in range({size})]
grid[0][0] = grid[-1][-1] = 0
{fn}(grid)
"""


def within_budget(test, fn):
    code = SCRIPT.format(fn=fn, size=SIZE)
    try:
        subprocess.run([sys.executable, "-c", code], cwd=ROOT, timeout=BUDGET, check=True)
    except subprocess.TimeoutExpired:
        test.fail(f"{fn} took longer than {BUDGET}s on a {SIZE}x{SIZE} grid")


class Budget(unittest.TestCase):
    def test_count_paths(self):
        within_budget(self, "count_paths")

    def test_min_cost(self):
        within_budget(self, "min_cost")

    def test_max_gold(self):
        within_budget(self, "max_gold")


if __name__ == "__main__":
    unittest.main()
