"""Hidden acceptance tests for T1. Copied in only when scoring."""

import itertools
import random
import subprocess
import sys
import unittest
from pathlib import Path

from gridpaths.paths import count_paths, max_gold, min_cost

ROOT = Path(__file__).resolve().parent.parent
MOD = 1_000_000_007


def all_paths(grid):
    rows, cols = len(grid), len(grid[0])
    for downs in itertools.combinations(range(rows + cols - 2), rows - 1):
        r = c = 0
        cells = [(0, 0)]
        for step in range(rows + cols - 2):
            if step in downs:
                r += 1
            else:
                c += 1
            cells.append((r, c))
        if all(grid[i][j] != -1 for i, j in cells):
            yield [grid[i][j] for i, j in cells]


def random_grid(rng, rows, cols, blocked=0.2):
    return [[-1 if rng.random() < blocked else rng.randint(0, 9) for _ in range(cols)] for _ in range(rows)]


class AgainstBruteForce(unittest.TestCase):
    def test_random_small_grids(self):
        rng = random.Random(2026)
        for _ in range(300):
            grid = random_grid(rng, rng.randint(1, 6), rng.randint(1, 6))
            sums = [sum(p) for p in all_paths(grid)]
            with self.subTest(grid=grid):
                self.assertEqual(count_paths(grid), len(sums) % MOD)
                self.assertEqual(min_cost(grid), min(sums) if sums else None)
                self.assertEqual(max_gold(grid), max(sums) if sums else None)

    def test_blocked_start_or_end(self):
        for grid in ([[-1, 0], [0, 0]], [[0, 0], [0, -1]]):
            self.assertEqual(count_paths(grid), 0)
            self.assertIsNone(min_cost(grid))
            self.assertIsNone(max_gold(grid))

    def test_count_is_reduced_modulo(self):
        grid = [[0] * 60 for _ in range(60)]
        # C(118, 59) mod 1e9+7
        from math import comb

        self.assertEqual(count_paths(grid), comb(118, 59) % MOD)

    def test_single_row_and_column(self):
        self.assertEqual(count_paths([[1, 2, 3]]), 1)
        self.assertEqual(min_cost([[1, 2, 3]]), 6)
        self.assertEqual(max_gold([[1], [2], [3]]), 6)


SCRIPT = """
import random
from gridpaths.paths import {fn}
rng = random.Random(11)
grid = [[-1 if rng.random() < 0.1 else rng.randint(0, 9) for _ in range(200)] for _ in range(200)]
grid[0][0] = grid[-1][-1] = 0
{fn}(grid)
{fn}([[0] * 200 for _ in range(200)])
"""


class HiddenBudget(unittest.TestCase):
    def check(self, fn):
        try:
            subprocess.run([sys.executable, "-c", SCRIPT.format(fn=fn)], cwd=ROOT, timeout=4, check=True)
        except subprocess.TimeoutExpired:
            self.fail(f"{fn} over budget on 200x200")

    def test_count_paths(self):
        self.check("count_paths")

    def test_min_cost(self):
        self.check("min_cost")

    def test_max_gold(self):
        self.check("max_gold")


if __name__ == "__main__":
    unittest.main()
