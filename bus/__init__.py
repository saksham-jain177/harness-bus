"""harness-bus: a local message bus for AI agent harnesses."""

from .adapter import Adapter, FakeAdapter
from .models import Envelope, ParticipantCard, Receipt
from .router import pump
from .store import BusError, HopCapExceeded, Store, UnknownSender

__all__ = [
    "Adapter", "FakeAdapter", "Envelope", "ParticipantCard", "Receipt",
    "pump", "Store", "BusError", "HopCapExceeded", "UnknownSender",
]
__version__ = "0.1.0"
