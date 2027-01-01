"""The hours when the display sleeps, like 23:00 to 06:30."""

import re
from dataclasses import dataclass
from datetime import time

TIME_RE = re.compile(r"^([01][0-9]|2[0-3]):[0-5][0-9]$")


@dataclass(frozen=True)
class SleepHours:
    start: time
    end: time

    def __contains__(self, now: time) -> bool:
        """From start up to, but not including, end; past midnight if start is later than end."""
        if self.start < self.end:
            return self.start <= now < self.end
        return now >= self.start or now < self.end


def parse_sleep_hours(start: str | None, end: str | None, where: str) -> SleepHours | None:
    """From two "HH:MM" settings; None if both are empty. `where` names them in errors."""
    if not start and not end:
        return None
    if not start or not end:
        raise ValueError(f"{where}: set both times, or neither")
    for value in (start, end):
        if not TIME_RE.match(value):
            raise ValueError(f'{where}: must look like "23:00", not {value!r}')
    if start == end:
        raise ValueError(f"{where}: the times must differ")
    return SleepHours(time.fromisoformat(start), time.fromisoformat(end))
