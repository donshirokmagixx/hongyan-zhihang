"""Explicit pre-dispatch refusal, distinct from an ambiguous transport outcome."""
from .store import Conflict


class StartNotDispatched(Conflict):
    """Only raised while no native run has been accepted or motion replayed."""


class CaptureNotStarted(Conflict):
    """The accepted motion is separate; no capture worker or ledger was started."""
    def __init__(self,run_id,message):
        self.run_id=run_id
        super().__init__(message)
