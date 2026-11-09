import heapq
import math
from typing import Dict, List, Optional, Tuple

from .grid_map import GridMap


class AStarPlanningError(RuntimeError):
    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code = code


_NEIGHBORS = [
    (-1, 0, 1.0),
    (1, 0, 1.0),
    (0, -1, 1.0),
    (0, 1, 1.0),
    (-1, -1, math.sqrt(2.0)),
    (-1, 1, math.sqrt(2.0)),
    (1, -1, math.sqrt(2.0)),
    (1, 1, math.sqrt(2.0)),
]


def _heuristic(a: Tuple[int, int], b: Tuple[int, int]) -> float:
    return math.hypot(a[0] - b[0], a[1] - b[1])


def _bresenham_cells(a: Tuple[int, int], b: Tuple[int, int]) -> List[Tuple[int, int]]:
    x0, y0 = a[1], a[0]
    x1, y1 = b[1], b[0]
    cells: List[Tuple[int, int]] = []
    dx = abs(x1 - x0)
    dy = abs(y1 - y0)
    sx = 1 if x0 < x1 else -1
    sy = 1 if y0 < y1 else -1
    err = dx - dy

    while True:
        cells.append((y0, x0))
        if x0 == x1 and y0 == y1:
            break
        e2 = 2 * err
        if e2 > -dy:
            err -= dy
            x0 += sx
        if e2 < dx:
            err += dx
            y0 += sy
    return cells


def _line_of_sight_free(grid_map: GridMap, a: Tuple[int, int], b: Tuple[int, int]) -> bool:
    for i, j in _bresenham_cells(a, b):
        if grid_map.is_occupied(i, j):
            return False
    return True


def _smooth_path(grid_map: GridMap, idx_path: List[Tuple[int, int]]) -> List[Tuple[int, int]]:
    if len(idx_path) <= 2:
        return idx_path
    smoothed: List[Tuple[int, int]] = [idx_path[0]]
    anchor = 0
    while anchor < len(idx_path) - 1:
        next_anchor = anchor + 1
        for probe in range(len(idx_path) - 1, anchor, -1):
            if _line_of_sight_free(grid_map, idx_path[anchor], idx_path[probe]):
                next_anchor = probe
                break
        smoothed.append(idx_path[next_anchor])
        anchor = next_anchor
    return smoothed


def _recover_path(
    came_from: Dict[Tuple[int, int], Tuple[int, int]],
    end_node: Tuple[int, int],
) -> List[Tuple[int, int]]:
    path = [end_node]
    while path[-1] in came_from:
        path.append(came_from[path[-1]])
    path.reverse()
    return path


def plan_path(
    grid_map: GridMap,
    start_xy: Tuple[float, float],
    goal_xy: Tuple[float, float],
    smooth: bool = True,
) -> List[Tuple[float, float]]:
    start_idx = grid_map.world_to_grid(start_xy[0], start_xy[1])
    goal_idx = grid_map.world_to_grid(goal_xy[0], goal_xy[1])

    if not grid_map.in_bounds(*start_idx):
        raise AStarPlanningError("START_OOB", f"start out of map bounds: {start_xy}")
    if not grid_map.in_bounds(*goal_idx):
        raise AStarPlanningError("GOAL_OOB", f"goal out of map bounds: {goal_xy}")

    if grid_map.is_occupied(*start_idx):
        replacement = grid_map.nearest_free_idx(*start_idx)
        if replacement is None:
            raise AStarPlanningError("START_BLOCKED", "start in obstacle and no nearby free cell")
        start_idx = replacement
    if grid_map.is_occupied(*goal_idx):
        replacement = grid_map.nearest_free_idx(*goal_idx)
        if replacement is None:
            raise AStarPlanningError("GOAL_BLOCKED", "goal in obstacle and no nearby free cell")
        goal_idx = replacement

    open_heap: List[Tuple[float, float, Tuple[int, int]]] = []
    heapq.heappush(open_heap, (0.0, 0.0, start_idx))
    g_score: Dict[Tuple[int, int], float] = {start_idx: 0.0}
    came_from: Dict[Tuple[int, int], Tuple[int, int]] = {}
    visited = set()

    while open_heap:
        _, g_curr, current = heapq.heappop(open_heap)
        if current in visited:
            continue
        visited.add(current)

        if current == goal_idx:
            idx_path = _recover_path(came_from, current)
            if smooth:
                idx_path = _smooth_path(grid_map, idx_path)
            return [grid_map.grid_to_world(i, j) for i, j in idx_path]

        for di, dj, step_cost in _NEIGHBORS:
            ni = current[0] + di
            nj = current[1] + dj
            neighbor = (ni, nj)
            if not grid_map.in_bounds(ni, nj):
                continue
            if grid_map.is_occupied(ni, nj):
                continue

            tentative = g_curr + step_cost
            if tentative >= g_score.get(neighbor, float("inf")):
                continue

            came_from[neighbor] = current
            g_score[neighbor] = tentative
            f_score = tentative + _heuristic(neighbor, goal_idx)
            heapq.heappush(open_heap, (f_score, tentative, neighbor))

    raise AStarPlanningError("NO_PATH", "A* failed to find a feasible path")


def path_length(path_xy: List[Tuple[float, float]]) -> float:
    if len(path_xy) < 2:
        return 0.0
    total = 0.0
    for a, b in zip(path_xy[:-1], path_xy[1:]):
        total += math.hypot(b[0] - a[0], b[1] - a[1])
    return float(total)

