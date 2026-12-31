"""Real-time departures for selected quays from Entur's Journey Planner v3 (GraphQL).

API: https://developer.entur.no/docs/open-services/journey-planner
Terms (https://developer.entur.no/terms-of-service), which this client follows:
  * identify the client with an ET-Client-Name header, "<company>-<application>"
  * stay within the rate limits (one request per render is far below them)
  * credit Entur under the NLOD licence
"""

import logging
import math
import tomllib
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

import aiohttp

_LOGGER = logging.getLogger(__name__)

URL = "https://api.entur.io/journey-planner/v3/graphql"
# Fetch more than we show: departures sooner than a quay's min_minutes are
# skipped, and so are ones that leave while a failed fetch keeps old data.
# The per-line-and-destination cap keeps a frequent line from crowding out
# the others at a quay served by several lines.
FETCH_PER_QUAY = 30
FETCH_PER_LINE_AND_DESTINATION = 5

QUERY = """
query ($ids: [String]!, $n: Int!, $perLine: Int!) {
  quays(ids: $ids) {
    id
    name
    publicCode
    estimatedCalls(
      numberOfDepartures: $n
      numberOfDeparturesPerLineAndDestinationDisplay: $perLine
      timeRange: 14400
    ) {
      realtime
      cancellation
      expectedDepartureTime
      aimedDepartureTime
      destinationDisplay { frontText }
      serviceJourney { line { publicCode } }
    }
  }
}
"""


@dataclass(frozen=True)
class QuaySpec:
    id: str  # NeTEx ID, e.g. "NSR:Quay:104050"
    name: str  # short name shown at the start of the row
    min_minutes: int = 0  # hide departures sooner than this (time to walk there)
    mode: str = "TRAM"  # one of MODES; picks the icon in front of the name


MODES = ("TRAM", "METRO")


def load_quays(path: Path) -> tuple[QuaySpec, ...]:
    """Read quays from a TOML file (see quays.example.toml)."""
    with path.open("rb") as f:
        data = tomllib.load(f)
    return parse_quays(data.get("quay", []), str(path))


def parse_quays(entries: list, source: str) -> tuple[QuaySpec, ...]:
    """Validate quay entries from the TOML file or the app options.

    Raises ValueError naming the source and quay number on invalid entries,
    so a typo stops the server at startup instead of hiding a row.
    """
    specs = []
    for i, entry in enumerate(entries, start=1):
        where = f"{source}: quay #{i}"
        if not isinstance(entry, dict):
            raise ValueError(f"{where}: expected a table with id and name")  # noqa: TRY004 - all config errors are ValueError
        unknown = set(entry) - {"id", "name", "min_minutes", "mode"}
        if unknown:
            raise ValueError(f"{where}: unknown keys {sorted(unknown)}")
        quay_id, name, min_minutes = entry.get("id"), entry.get("name"), entry.get("min_minutes", 0)
        if not isinstance(quay_id, str) or not quay_id.startswith("NSR:Quay:"):
            raise ValueError(f'{where}: id must be a quay ID like "NSR:Quay:104050"')
        if not isinstance(name, str) or not name.strip():
            raise ValueError(f"{where}: name is required")
        if not isinstance(min_minutes, int) or isinstance(min_minutes, bool) or min_minutes < 0:
            raise ValueError(f"{where}: min_minutes must be a whole number of minutes, 0 or more")
        mode = entry.get("mode", "TRAM")
        if not isinstance(mode, str) or mode.upper() not in MODES:
            raise ValueError(f"{where}: mode must be one of {', '.join(repr(m) for m in MODES)}")
        specs.append(QuaySpec(quay_id, name.strip(), min_minutes, mode.upper()))
    return tuple(specs)


@dataclass(frozen=True)
class Departure:
    line: str
    destination: str
    expected: datetime  # real-time estimate when available, else the timetable
    aimed: datetime
    realtime: bool
    cancelled: bool


def minutes_until(departure: Departure, now: datetime) -> int:
    """Whole minutes left, rounded down: 4 min 50 s shows as 4."""
    return math.floor((departure.expected - now).total_seconds() / 60)


@dataclass(frozen=True)
class QuayDepartures:
    quay_id: str
    name: str
    departures: tuple[Departure, ...]
    min_minutes: int = 0
    mode: str = "TRAM"

    def by_line(self, now: datetime, per_line: int) -> tuple[tuple[str, tuple[Departure, ...]], ...]:
        """The next `per_line` departures of each line, at least min_minutes away.

        Lines are ordered by their first departure. Departures to different
        destinations on the same line are merged.
        """
        lines: dict[str, list[Departure]] = {}
        for dep in sorted(self.departures, key=lambda d: d.expected):
            if minutes_until(dep, now) < self.min_minutes:
                continue
            deps = lines.setdefault(dep.line, [])
            if len(deps) < per_line:
                deps.append(dep)
        return tuple((line, tuple(deps)) for line, deps in lines.items())


def parse_departures(payload: dict, specs: tuple[QuaySpec, ...]) -> tuple[QuayDepartures, ...]:
    if payload.get("errors"):
        raise ValueError(f"Entur: {payload['errors'][0].get('message', payload['errors'])}")
    by_id = {q["id"]: q for q in payload["data"]["quays"] if q}
    result = []
    for spec in specs:  # keep the configured order
        quay = by_id.get(spec.id)
        if quay is None:
            _LOGGER.warning("Entur has no quay %s", spec.id)
            continue
        departures = tuple(
            Departure(
                line=call["serviceJourney"]["line"]["publicCode"] or "?",
                destination=call["destinationDisplay"]["frontText"],
                expected=datetime.fromisoformat(call["expectedDepartureTime"]),
                aimed=datetime.fromisoformat(call["aimedDepartureTime"]),
                realtime=call["realtime"],
                cancelled=call["cancellation"],
            )
            for call in quay["estimatedCalls"]
        )
        result.append(QuayDepartures(spec.id, spec.name, departures, spec.min_minutes, spec.mode))
    return tuple(result)


async def fetch_departures(
    session: aiohttp.ClientSession,
    specs: tuple[QuaySpec, ...],
    client_name: str,
    url: str = URL,
) -> tuple[QuayDepartures, ...]:
    variables = {"ids": [s.id for s in specs], "n": FETCH_PER_QUAY, "perLine": FETCH_PER_LINE_AND_DESTINATION}
    body = {"query": QUERY, "variables": variables}
    headers = {"ET-Client-Name": client_name}
    timeout = aiohttp.ClientTimeout(total=10)
    async with session.post(url, json=body, headers=headers, timeout=timeout) as resp:
        resp.raise_for_status()
        payload = await resp.json()
    return parse_departures(payload, specs)
