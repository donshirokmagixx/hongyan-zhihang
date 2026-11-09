from abc import ABC, abstractmethod
from dataclasses import dataclass
from typing import Optional, Tuple

from astar_stack.core.grid_map import GridMap


@dataclass
class LocalPolicyContext:
    current_xy: Tuple[float, float]
    goal_xy: Tuple[float, float]
    path_index: int
    path_deviation_m: float
    nearest_obstacle_m: float
    current_target_xy: Tuple[float, float]
    grid_map: GridMap


class LocalPolicy(ABC):
    @abstractmethod
    def should_activate(self, ctx: LocalPolicyContext) -> bool:
        raise NotImplementedError

    @abstractmethod
    def compute_override_target(self, ctx: LocalPolicyContext) -> Optional[Tuple[float, float]]:
        raise NotImplementedError

