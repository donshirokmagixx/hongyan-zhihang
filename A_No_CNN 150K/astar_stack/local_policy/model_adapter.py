from typing import Optional, Tuple

from .base import LocalPolicy, LocalPolicyContext


class ModelLocalPolicyAdapter(LocalPolicy):
    """
    Placeholder for future learned local policy integration.

    Expected future contract:
    - load a learned model in __init__
    - use `LocalPolicyContext` to produce an override target
    """

    def __init__(self, model_path: str = ""):
        self.model_path = model_path

    def should_activate(self, ctx: LocalPolicyContext) -> bool:
        # Keep disabled until an actual learned model is integrated.
        return False

    def compute_override_target(self, ctx: LocalPolicyContext) -> Optional[Tuple[float, float]]:
        return None

