from __future__ import annotations

from dataclasses import dataclass
from typing import Optional

from .enums import EventType


@dataclass(frozen=True)
class Event:
    """An event fed into apply_event. `type` selects the transition; the
    optional fields carry whatever payload that transition needs.
    """

    type: EventType
    external_ref: Optional[str] = None
    """Used by RECONCILE_MATCHED / RECONCILE_MISMATCH to attach a bank ref."""
