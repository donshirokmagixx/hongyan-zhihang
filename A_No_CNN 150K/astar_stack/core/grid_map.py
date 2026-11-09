import math
from dataclasses import dataclass
from pathlib import Path
from typing import List, Optional, Tuple

import numpy as np


@dataclass
class GridMap:
    origin_x: float
    origin_y: float
    resolution: float
    occupancy: np.ndarray  # shape: (rows_y, cols_x), True means obstacle

    def __post_init__(self) -> None:
        if self.resolution <= 0:
            raise ValueError("resolution must be positive")
        if self.occupancy.ndim != 2:
            raise ValueError("occupancy must be 2D")
        self.occupancy = self.occupancy.astype(bool)

    @property
    def height(self) -> int:
        return int(self.occupancy.shape[0])

    @property
    def width(self) -> int:
        return int(self.occupancy.shape[1])

    @property
    def x_max(self) -> float:
        return self.origin_x + (self.width - 1) * self.resolution

    @property
    def y_max(self) -> float:
        return self.origin_y + (self.height - 1) * self.resolution

    def world_to_grid(self, x: float, y: float) -> Tuple[int, int]:
        j = int(round((x - self.origin_x) / self.resolution))
        i = int(round((y - self.origin_y) / self.resolution))
        return i, j

    def grid_to_world(self, i: int, j: int) -> Tuple[float, float]:
        x = self.origin_x + j * self.resolution
        y = self.origin_y + i * self.resolution
        return float(x), float(y)

    def in_bounds(self, i: int, j: int) -> bool:
        return 0 <= i < self.height and 0 <= j < self.width

    def is_occupied(self, i: int, j: int) -> bool:
        if not self.in_bounds(i, j):
            return True
        return bool(self.occupancy[i, j])

    def is_free_world(self, x: float, y: float) -> bool:
        i, j = self.world_to_grid(x, y)
        return self.in_bounds(i, j) and not self.is_occupied(i, j)

    def nearest_free_idx(self, start_i: int, start_j: int, max_radius_cells: int = 80) -> Optional[Tuple[int, int]]:
        if self.in_bounds(start_i, start_j) and not self.is_occupied(start_i, start_j):
            return start_i, start_j

        for r in range(1, max_radius_cells + 1):
            i_min = start_i - r
            i_max = start_i + r
            j_min = start_j - r
            j_max = start_j + r
            for i in range(i_min, i_max + 1):
                for j in (j_min, j_max):
                    if self.in_bounds(i, j) and not self.is_occupied(i, j):
                        return i, j
            for j in range(j_min + 1, j_max):
                for i in (i_min, i_max):
                    if self.in_bounds(i, j) and not self.is_occupied(i, j):
                        return i, j
        return None

    def nearest_obstacle_idx(self, start_i: int, start_j: int, max_radius_cells: int = 80) -> Optional[Tuple[int, int]]:
        if self.in_bounds(start_i, start_j) and self.is_occupied(start_i, start_j):
            return start_i, start_j

        for r in range(1, max_radius_cells + 1):
            i_min = start_i - r
            i_max = start_i + r
            j_min = start_j - r
            j_max = start_j + r
            for i in range(i_min, i_max + 1):
                for j in (j_min, j_max):
                    if self.in_bounds(i, j) and self.is_occupied(i, j):
                        return i, j
            for j in range(j_min + 1, j_max):
                for i in (i_min, i_max):
                    if self.in_bounds(i, j) and self.is_occupied(i, j):
                        return i, j
        return None

    def min_obstacle_distance(self, x: float, y: float, max_search_m: float = 40.0) -> float:
        i, j = self.world_to_grid(x, y)
        max_cells = max(1, int(math.ceil(max_search_m / self.resolution)))
        nearest = self.nearest_obstacle_idx(i, j, max_cells)
        if nearest is None:
            return float(max_search_m)
        ox, oy = self.grid_to_world(nearest[0], nearest[1])
        return float(math.hypot(x - ox, y - oy))

    def inflate(self, radius_m: float) -> "GridMap":
        if radius_m <= 0:
            return GridMap(self.origin_x, self.origin_y, self.resolution, self.occupancy.copy())
        radius_cells = int(math.ceil(radius_m / self.resolution))
        if radius_cells <= 0:
            return GridMap(self.origin_x, self.origin_y, self.resolution, self.occupancy.copy())

        offsets: List[Tuple[int, int]] = []
        for di in range(-radius_cells, radius_cells + 1):
            for dj in range(-radius_cells, radius_cells + 1):
                if di * di + dj * dj <= radius_cells * radius_cells:
                    offsets.append((di, dj))

        inflated = self.occupancy.copy()
        obstacle_cells = np.argwhere(self.occupancy)
        for i, j in obstacle_cells:
            for di, dj in offsets:
                ni = int(i + di)
                nj = int(j + dj)
                if self.in_bounds(ni, nj):
                    inflated[ni, nj] = True
        return GridMap(self.origin_x, self.origin_y, self.resolution, inflated)

    def save_npz(self, file_path: str) -> None:
        path = Path(file_path)
        path.parent.mkdir(parents=True, exist_ok=True)
        np.savez_compressed(
            str(path),
            origin_x=float(self.origin_x),
            origin_y=float(self.origin_y),
            resolution=float(self.resolution),
            occupancy=self.occupancy.astype(np.uint8),
        )

    @staticmethod
    def load_npz(file_path: str) -> "GridMap":
        data = np.load(str(file_path))
        return GridMap(
            origin_x=float(data["origin_x"]),
            origin_y=float(data["origin_y"]),
            resolution=float(data["resolution"]),
            occupancy=data["occupancy"].astype(bool),
        )

