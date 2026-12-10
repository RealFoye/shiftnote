# gridpaths

Path helpers for warehouse floor grids.

A grid is a list of rows, and each row is a list of ints. `-1` marks a blocked cell; any other value (0 or more) is what the cell costs, or how much gold it holds. A path starts at the top-left cell, ends at the bottom-right cell, moves only right or down, and never enters a blocked cell.

| Function (in `gridpaths/paths.py`) | Returns |
|---|---|
| `count_paths(grid)` | the number of paths, modulo 1_000_000_007 |
| `min_cost(grid)` | the smallest sum of cell values along a path, or `None` if there is no path |
| `max_gold(grid)` | the largest sum of cell values along a path, or `None` if there is no path |

The start and end cells count toward the sums. If either of them is blocked, there is no path.

Run the tests with `python3 -m unittest discover -s tests`. See CONTRIBUTING.md for conventions and the performance budget.
