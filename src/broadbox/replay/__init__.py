"""The replay kit (contract 5.8): BroadBox's `oracle` and `evaluate` for a recorded table, with no creator code."""

from .kit import InvalidExample, KitError, ReplayKit, Slot
from .measures import MEASURES
from .table import Table, key_text, read_table

__all__ = ["MEASURES", "InvalidExample", "KitError", "ReplayKit", "Slot", "Table", "key_text", "read_table"]
