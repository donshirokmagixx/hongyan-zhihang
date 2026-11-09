import unittest

import numpy as np

from astar_stack.core.astar_planner import AStarPlanningError, plan_path
from astar_stack.core.grid_map import GridMap


class TestAStarCore(unittest.TestCase):
    def test_plan_with_gap(self):
        occ = np.zeros((30, 30), dtype=bool)
        occ[15, :] = True
        occ[15, 14:16] = False  # add a door
        grid = GridMap(origin_x=0.0, origin_y=0.0, resolution=1.0, occupancy=occ)
        path = plan_path(grid, (2.0, 2.0), (28.0, 28.0), smooth=True)
        self.assertGreaterEqual(len(path), 2)
        self.assertAlmostEqual(path[0][0], 2.0, delta=1.0)
        self.assertAlmostEqual(path[-1][0], 28.0, delta=1.0)

    def test_no_path_raises(self):
        occ = np.ones((20, 20), dtype=bool)
        occ[2, 2] = False
        occ[17, 17] = False
        grid = GridMap(origin_x=0.0, origin_y=0.0, resolution=1.0, occupancy=occ)
        with self.assertRaises(AStarPlanningError):
            plan_path(grid, (2.0, 2.0), (17.0, 17.0), smooth=False)


if __name__ == "__main__":
    unittest.main()
