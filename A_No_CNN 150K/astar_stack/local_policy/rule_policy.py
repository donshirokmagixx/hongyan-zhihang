import math
from typing import Optional, Tuple

from .base import LocalPolicy, LocalPolicyContext


class RuleBasedLocalPolicy(LocalPolicy):
    """Fallback local policy used before any learned local policy is integrated."""

    def __init__(
        self,
        obstacle_trigger_m: float = 8.0,
        deviation_trigger_m: float = 12.0,
        sidestep_m: float = 12.0,
        obstacle_search_m: float = 25.0,
    ):
        self.obstacle_trigger_m = obstacle_trigger_m
        self.deviation_trigger_m = deviation_trigger_m
        self.sidestep_m = sidestep_m
        self.obstacle_search_m = obstacle_search_m

    def should_activate(self, ctx: LocalPolicyContext) -> bool:
        return (
            ctx.nearest_obstacle_m <= self.obstacle_trigger_m
            or ctx.path_deviation_m >= self.deviation_trigger_m
        )

    def compute_override_target(self, ctx: LocalPolicyContext) -> Optional[Tuple[float, float]]:
        i, j = ctx.grid_map.world_to_grid(ctx.current_xy[0], ctx.current_xy[1])
        nearest = ctx.grid_map.nearest_obstacle_idx(
            i, j, max_radius_cells=int(math.ceil(self.obstacle_search_m / ctx.grid_map.resolution))
        )
        if nearest is None:
            return None

        ox, oy = ctx.grid_map.grid_to_world(nearest[0], nearest[1])
        vx = ctx.current_xy[0] - ox
        vy = ctx.current_xy[1] - oy
        n = math.hypot(vx, vy)
        if n < 1e-6:
            # Degenerate case: pick a perpendicular direction to the global target.
            gx = ctx.goal_xy[0] - ctx.current_xy[0]
            gy = ctx.goal_xy[1] - ctx.current_xy[1]
            g_norm = math.hypot(gx, gy)
            if g_norm < 1e-6:
                return None
            vx = -gy / g_norm
            vy = gx / g_norm
        else:
            vx /= n
            vy /= n

        tx = ctx.current_xy[0] + vx * self.sidestep_m
        ty = ctx.current_xy[1] + vy * self.sidestep_m

        if not ctx.grid_map.is_free_world(tx, ty):
            # If sidestep falls into an obstacle, give up override and let replanning handle it.
            return None
        return float(tx), float(ty)

