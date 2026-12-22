"""The statistics a reader sees, worked out only from real data."""
from dataclasses import dataclass
from datetime import date


@dataclass
class DayBook:
    """One calendar day. pages is None when the day was read but has no real page count."""
    day: date
    read: bool
    pages: float | None
