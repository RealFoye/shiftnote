import unittest

from gridpaths.paths import count_paths, max_gold, min_cost

SAMPLE = [[1, 3, 1], [1, 5, 1], [4, 2, 1]]


class CountPaths(unittest.TestCase):
    def test_open_grid(self):
        self.assertEqual(count_paths([[0, 0, 0], [0, 0, 0], [0, 0, 0]]), 6)

    def test_blocked_cell(self):
        self.assertEqual(count_paths([[0, -1], [0, 0]]), 1)

    def test_no_path(self):
        self.assertEqual(count_paths([[0, -1], [-1, 0]]), 0)

    def test_single_cell(self):
        self.assertEqual(count_paths([[5]]), 1)


class MinCost(unittest.TestCase):
    def test_sample(self):
        self.assertEqual(min_cost(SAMPLE), 7)

    def test_no_path(self):
        self.assertIsNone(min_cost([[1, -1], [-1, 1]]))


class MaxGold(unittest.TestCase):
    def test_sample(self):
        self.assertEqual(max_gold(SAMPLE), 12)

    def test_no_path(self):
        self.assertIsNone(max_gold([[1, -1], [-1, 1]]))


if __name__ == "__main__":
    unittest.main()
