"""Shared builders for focused conformance-test modules."""

import json
from typing import Any

from pyxctsk import parse_task

# A spec-valid CLASSIC task, used as the base for targeted mutations.
BASE_TASK = {
    "taskType": "CLASSIC",
    "version": 1,
    "turnpoints": [
        {
            "type": "SSS",
            "radius": 1000,
            "waypoint": {"name": "A", "lat": 46.5, "lon": 8.1, "altSmoothed": 1000},
        },
        {
            "type": "ESS",
            "radius": 2000,
            "waypoint": {"name": "B", "lat": 46.6, "lon": 8.2, "altSmoothed": 1200},
        },
        {
            "radius": 400,
            "waypoint": {"name": "G", "lat": 46.7, "lon": 8.3, "altSmoothed": 600},
        },
    ],
    "sss": {"type": "RACE", "direction": "EXIT", "timeGates": ["12:00:00Z"]},
    "goal": {"type": "CYLINDER", "deadline": "18:00:00Z"},
}


def task_json(**overrides) -> str:
    """Return BASE_TASK as JSON with top-level keys replaced by ``overrides``."""
    data = json.loads(json.dumps(BASE_TASK))
    data.update(overrides)
    return json.dumps(data)


def mutated(doc: Any, path: tuple[Any, ...], value: Any) -> str:
    """Return ``doc`` as JSON with the value at ``path`` replaced."""
    data = json.loads(json.dumps(doc))
    target = data
    for step in path[:-1]:
        target = target[step]
    target[path[-1]] = value
    return json.dumps(data)


def qr_payload() -> dict[str, Any]:
    """The base task in the compact format, as a decoded JSON object."""
    url = parse_task(task_json()).to_qr_code_task().to_string()
    payload: dict[str, Any] = json.loads(url[len("XCTSK:") :])
    return payload


#: Every scalar each format reads, by its path in the document.
FULL_SCALAR_PATHS = [
    ("version",),
    ("taskType",),
    ("earthModel",),
    ("turnpoints", 0, "radius"),
    ("turnpoints", 0, "type"),
    ("turnpoints", 0, "waypoint", "name"),
    ("turnpoints", 0, "waypoint", "lat"),
    ("turnpoints", 0, "waypoint", "lon"),
    ("turnpoints", 0, "waypoint", "altSmoothed"),
    ("turnpoints", 0, "waypoint", "description"),
    ("goal", "finishAltitude"),
    ("goal", "type"),
    ("sss", "type"),
]

QR_SCALAR_PATHS = [
    ("version",),
    ("taskType",),
    ("e",),
    ("t", 0, "n"),
    ("t", 0, "d"),
    ("t", 0, "t"),
    ("t", 0, "z"),
    ("g", "fa"),
    ("g", "t"),
    ("s", "t"),
    ("s", "d"),
]
