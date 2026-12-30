"""XCTrack QR Code Task Format (Version 2).

Implements the XCTrack QR code task format for compact, efficient encoding of paragliding/hang gliding competition tasks.
This format is designed for QR code transfer, minimizing data size for reliable scanning in challenging conditions (e.g., direct sunlight).

Features:
- Polyline-encoded turnpoint coordinates (Google's polyline algorithm, ~0.8m lossy compression)
- Turnpoint metadata: altitude, radius, name, type, description
- Compressed time representations for takeoff, start, and goal
- Optional and backward-compatible fields to reduce QR payload
- Supports CLASSIC and WAYPOINTS task types
- Optional earth model (WGS84 or FAI sphere)
- Time gates for start/goal

Format details:
- Full and simplified (waypoints-only) JSON structures
- Field order and presence optimized for XCTrack compatibility
- See: https://xctrack.org/Competition_Interfaces.html
- Reference polyline implementation: https://gitlab.com/xcontest-public/xctrack-public/-/snippets/1927372

This module provides:
- `QRCodeTask` dataclass for QR code task representation
- Conversion to/from regular Task objects
- Serialization to JSON and XCTSK: URL strings
- Parsing from QR code strings and JSON.
"""

import base64
import binascii
import zlib
from dataclasses import dataclass, field, replace
from typing import TYPE_CHECKING, Any, Mapping, MutableMapping

from ..exceptions import MalformedPayloadError
from ..model.enums import EarthModel, TaskType
from ..model.passthrough import QR_EXTENSIONS_KEY
from ..model.shape import (
    DEFAULTED,
    INTEGER,
    Discriminator,
    Field,
    Optionality,
    Shape,
    Value,
    describe,
    dump_json,
    list_codec,
    load_json,
    require_object,
    shape_codec,
    wire_int_codec,
)
from ..model.validation import TaskStructure, ValidationIssue, validate_structure
from .models import (
    QR_GOAL_SHAPE,
    QR_SSS_SHAPE,
    QR_TAKEOFF_SHAPE,
    QR_TURNPOINT_SHAPE,
    QR_WAYPOINT_TURNPOINT_SHAPE,
    QRCodeGoal,
    QRCodeSSS,
    QRCodeTakeoff,
    QRCodeTurnpoint,
)

if TYPE_CHECKING:
    from ..model.task import Task

# Constants
QR_CODE_SCHEME = "XCTSK:"
# The spec's zlib+base64 variant: "It is recommended that the software accepts
# both XCTSK and XCTSKZ [...] In the future we prefer to use the XCTSKZ
# encoding." Reading both is mandatory; which one we write is the caller's
# choice, and XCTSK: stays the default so existing output is unchanged.
QR_CODE_SCHEME_COMPRESSED = "XCTSKZ:"

#: The most an ``XCTSKZ:`` payload may unpack to, in bytes. A QR code holds
#: under 3 kB and the largest task of the reference corpus is 5 kB of
#: JSON, while zlib packs repeated bytes a thousandfold: without a bound,
#: 270 kB of text unpacked to 200 MB before anything looked at it. A constant
#: with no setting, as the JSON nesting bound is.
MAX_UNPACKED_BYTES = 1024 * 1024
QR_CODE_TASK_VERSION = 2


def compress_payload(json_str: str) -> str:
    """Compress a QR payload to the ``XCTSKZ:`` body: zlib, then base64.

    Args:
        json_str: The task JSON to compress.

    Returns:
        str: The base64-encoded zlib stream, as ASCII.
    """
    return base64.b64encode(zlib.compress(json_str.encode("utf-8"))).decode("ascii")


def decompress_payload(payload: str) -> str:
    """Decompress an ``XCTSKZ:`` body back to task JSON.

    Never past :data:`MAX_UNPACKED_BYTES`: the stream is unpacked up to one
    byte beyond the limit and no further, so a payload built to unpack to
    gigabytes costs what a megabyte does.

    Args:
        payload: The base64-encoded zlib stream that followed ``XCTSKZ:``.

    Returns:
        str: The decompressed task JSON.

    Raises:
        MalformedPayloadError: If the payload is not valid base64, not a zlib
            stream, or unpacks to more than :data:`MAX_UNPACKED_BYTES`.
    """
    try:
        raw = base64.b64decode(payload, validate=True)
    except (binascii.Error, ValueError) as exc:
        raise MalformedPayloadError(
            f"XCTSKZ payload is not valid base64: {exc}"
        ) from exc

    stream = zlib.decompressobj()
    try:
        unpacked = stream.decompress(raw, MAX_UNPACKED_BYTES + 1)
    except zlib.error as exc:
        raise MalformedPayloadError(
            f"XCTSKZ payload is not a zlib stream: {exc}"
        ) from exc
    if len(unpacked) > MAX_UNPACKED_BYTES:
        raise MalformedPayloadError(
            f"XCTSKZ payload unpacks to more than {MAX_UNPACKED_BYTES} bytes"
        )
    if not stream.eof:
        # The words ``zlib.decompress`` has for it, which this replaced.
        raise MalformedPayloadError(
            "XCTSKZ payload is not a zlib stream: Error -5 while decompressing "
            "data: incomplete or truncated stream"
        )

    try:
        return unpacked.decode("utf-8")
    except UnicodeDecodeError as exc:
        raise MalformedPayloadError(
            f"XCTSKZ payload is not a zlib stream: {exc}"
        ) from exc


@dataclass
class QRCodeTask:
    """QR code task representation.

    Represents a complete XCTrack task in QR code format (version 2).

    This format is optimized for QR codes with efficient data representation:
    - Polyline-encoded turnpoint coordinates (lossy ~0.8m precision)
    - Compressed time representations
    - Optional fields to minimize data size
    - Backward compatibility with obsolete fields

    JSON structure:
    {
        "taskType": "CLASSIC" | "WAYPOINTS",
        "version": 2,
        "t": [turnpoints array],
        "s": {start section, optional},
        "g": {goal section, optional},
        "e": earth_model (optional, 0=WGS84 default, 1=FAI sphere),
        "to": takeoff_open_time (optional),
        "tc": takeoff_close_time (optional)
    }
    """

    version: int = QR_CODE_TASK_VERSION
    task_type: TaskType | None = None
    earth_model: EarthModel | None = None
    turnpoints: list[QRCodeTurnpoint] = field(default_factory=list)
    takeoff: QRCodeTakeoff | None = None
    sss: QRCodeSSS | None = None
    goal: QRCodeGoal | None = None
    extensions: list[dict[str, Any]] = field(default_factory=list)
    unknown: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        """Convert to dictionary for JSON serialization.

        Builds the QR code task dictionary in the precise field order required
        by the XCTrack format specification.

        The shape follows from :attr:`task_type` alone. A WAYPOINTS task is the
        simplified XC/Waypoints form, identified by ``"T": "W"``; anything else
        is the competition form, whose only defined ``taskType`` is
        ``"CLASSIC"``. To render a task in the other shape, change its type;
        see :meth:`as_waypoints`.

        Returns:
            Dictionary with QR code task format fields
        """
        return self._shape_for(self.task_type is TaskType.WAYPOINTS).write(self)

    @staticmethod
    def _shape_for(simplified: bool) -> "Shape[QRCodeTask]":
        """Return the table for one of this format's two shapes."""
        return QR_WAYPOINTS_TASK_SHAPE if simplified else QR_TASK_SHAPE

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "QRCodeTask":
        """Create from dictionary.

        Handles both full format and simplified XC/Waypoints format.

        Each format is identified by its own task-type key, and only that:
        ``T`` for the simplified one, ``taskType`` for the competition one.
        The competition format has no ``T``, so there is no ambiguity. Version
        is not part of the discriminator: a payload missing ``V`` is still
        plainly a waypoints task, and treating it as a competition one left the
        task type unset and swallowed ``T`` as an unknown key.

        The same discriminator picks the passthrough allow-list, so each shape
        is measured against the keys it actually reads: a competition key in a
        waypoints payload is unknown here, and is carried through rather than
        silently dropped.

        **The shape is decided once.** Deciding it twice, on two different
        inputs (here on the payload's keys, and in :meth:`to_dict` on
        :attr:`task_type`), would let :class:`_CompetitionTaskType` put the two
        into disagreement, because it reads the legacy ``"W"`` spelling that
        the competition shape's ``taskType`` sometimes carried: a payload read
        in one shape would write itself in the other and drop the goal, the
        earth model, the takeoff window and every turnpoint radius. Reducing
        the value here is what
        :meth:`as_waypoints` already means by "the copy is reduced to what the
        format can represent": an object must equal what re-reading its own
        payload produces.
        """
        document = require_object(data)
        task = cls._shape_for("T" in document).read(document)
        if task.task_type is TaskType.WAYPOINTS and "T" not in document:
            return task.as_waypoints()
        return task

    def to_json(self) -> str:
        """Convert to JSON string.

        Returns:
            Compact JSON string suitable for QR code embedding
        """
        return dump_json(self.to_dict(), layout="compact")

    def as_waypoints(self) -> "QRCodeTask":
        """Return this task as an XC/Waypoints one.

        Rendering the simplified shape is a change of task type, not a mode
        flag: ``to_dict`` follows :attr:`task_type` and nothing else.

        The copy is reduced to what the format can represent: "a simple route
        from waypoints without cylinders". Radii, turnpoint types, descriptions,
        the timing sections and the earth model are dropped, because the
        simplified payload has nowhere to put them. Serialized output is
        unchanged either way, since ``to_dict`` never writes those fields; what
        this reduces is the in-memory object, so it holds only values that
        reading the same payload back would produce. Extensions and unknown
        keys stay: the simplified payload does carry those.

        Returns:
            QRCodeTask: A copy typed WAYPOINTS, carrying only representable
            values.
        """
        return replace(
            self,
            task_type=TaskType.WAYPOINTS,
            turnpoints=[
                replace(
                    tp,
                    radius=0,
                    type=None,
                    description=None,
                )
                for tp in self.turnpoints
            ],
            earth_model=None,
            takeoff=None,
            sss=None,
            goal=None,
        )

    def to_string(self, compressed: bool = False) -> str:
        """Convert to a QR code URL string.

        Args:
            compressed: If True, emit the ``XCTSKZ:`` form: the same JSON
                zlib-compressed and base64-encoded, which the spec prefers going
                forward because it fits far more task into a scannable code.

        Returns:
            Complete QR code string with the XCTSK: or XCTSKZ: scheme prefix
        """
        if compressed:
            return QR_CODE_SCHEME_COMPRESSED + compress_payload(self.to_json())
        return QR_CODE_SCHEME + self.to_json()

    @classmethod
    def from_json(cls, json_str: str) -> "QRCodeTask":
        """Create from JSON string.

        Raises:
            MalformedPayloadError: If the string is not JSON, or not a task.
        """
        return cls.from_dict(load_json(json_str))

    @classmethod
    def from_string(cls, url_str: str) -> "QRCodeTask":
        """Create from a QR code URL string in either scheme.

        Both ``XCTSK:`` and ``XCTSKZ:`` are accepted, as the spec requires.

        Args:
            url_str: Complete QR code string with a scheme prefix

        Returns:
            QRCodeTask instance

        Raises:
            MalformedPayloadError: If the string carries neither scheme, or
                its payload cannot be decompressed or read.
        """
        if url_str.startswith(QR_CODE_SCHEME_COMPRESSED):
            payload = url_str[len(QR_CODE_SCHEME_COMPRESSED) :]
            return cls.from_json(decompress_payload(payload))

        if url_str.startswith(QR_CODE_SCHEME):
            return cls.from_json(url_str[len(QR_CODE_SCHEME) :])

        raise MalformedPayloadError(
            f"Invalid QR code scheme, expected {QR_CODE_SCHEME} "
            f"or {QR_CODE_SCHEME_COMPRESSED}"
        )

    def validate(self) -> "list[ValidationIssue]":
        """Check this payload against the spec's structural rules.

        Checked *as it arrived*. Converting to a ``Task`` first would invent a
        version, a ``CLASSIC`` task type and a CYLINDER goal that the payload
        never carried, so a report on the converted task is partly a report on
        the converter.

        This is the QR format's adapter onto the rules, which read a
        :class:`~pyxctsk.model.validation.TaskStructure`. The models hold the
        model's enums, so there is nothing to translate first.

        Returns:
            list[ValidationIssue]: One issue per violated rule; empty if this
            payload is structurally valid. Each stringifies to its message.
        """
        return validate_structure(
            TaskStructure(
                roles=[tp.type for tp in self.turnpoints],
                radii=[tp.radius for tp in self.turnpoints],
                turnpoint_extensions=[tp.extensions for tp in self.turnpoints],
                root_extensions=self.extensions,
                version=self.version,
                expected_version=QR_CODE_TASK_VERSION,
                is_waypoints_task=self.task_type is TaskType.WAYPOINTS,
                finish_altitude=self.goal.finish_altitude if self.goal else None,
            )
        )

    def to_task(self) -> "Task":
        """Convert to regular Task format.

        Returns:
            Task object with full format specification
        """
        from .conversion import qr_code_task_to_task

        return qr_code_task_to_task(self)


@dataclass(frozen=True)
class _CompetitionTaskType(Field):
    """``taskType``, which this shape reads more spellings than it writes.

    ``CLASSIC`` is the only value the competition shape defines; a WAYPOINTS
    task is the *other* shape, named by ``T``. So the key is read leniently,
    because older payloads did spell the waypoints type here (as ``WAYPOINTS``
    or ``W``), and written as the one constant this shape means.

    Lenient about spellings, not about values: anything else is refused as the
    full format refuses it, so ``"taskType": "FOO"`` is not read as absent and
    re-written as ``CLASSIC``.
    """

    @property
    def keys(self) -> tuple[str, ...]:
        """The competition shape's task-type key."""
        return ("taskType",)

    def read(self, data: Mapping[str, Any]) -> dict[str, Any]:
        """Accept either spelling of either type, or neither."""
        raw = data.get("taskType")
        if raw is None:
            return {}
        if raw == "CLASSIC":
            return {"task_type": TaskType.CLASSIC}
        if raw in ("WAYPOINTS", "W"):
            return {"task_type": TaskType.WAYPOINTS}
        raise MalformedPayloadError(f"{describe(raw)} is not a valid TaskType")

    def write(self, obj: Any, result: MutableMapping[str, Any]) -> None:
        """Write the only value this shape defines."""
        if obj.task_type is not None:
            result["taskType"] = "CLASSIC"


@dataclass(frozen=True)
class _TakeoffTimes(Field):
    """The takeoff window, which this format keeps at the root.

    Two keys and one attribute: ``to`` and ``tc`` are root keys rather than an
    object, and both are written even when there is no takeoff, as explicit
    nulls, which is what the reference producer emits and what the golden
    strings carry. A row owning two keys is what keeps that a row rather than a
    special case bolted onto the task's writer.
    """

    @property
    def keys(self) -> tuple[str, ...]:
        """Both root keys, in the order this format writes them."""
        return ("tc", "to")

    def read(self, data: Mapping[str, Any]) -> dict[str, Any]:
        """Rebuild the takeoff object from the two root keys."""
        times = {
            key: value
            for key, value in (("o", data.get("to")), ("c", data.get("tc")))
            if value is not None
        }
        if not times:
            return {}
        return {"takeoff": QR_TAKEOFF_SHAPE.read(times)}

    def write(self, obj: Any, result: MutableMapping[str, Any]) -> None:
        """Flatten the takeoff object back onto the root, nulls included."""
        rendered = QR_TAKEOFF_SHAPE.write(obj.takeoff) if obj.takeoff else {}
        result["tc"] = rendered.get("c")
        result["to"] = rendered.get("o")


#: WGS84 is the default, so the format omits it rather than spelling it out.
_NON_DEFAULT_EARTH_MODEL = Optionality(
    absent=lambda raw: raw is None,
    omit=lambda value: value is None or value is EarthModel.WGS84,
)

#: The nested sections are objects or they are not there. A value of the wrong
#: shape is not read rather than raising: it lands in ``unknown`` and travels
#: back out untouched, which is what this library does with anything it cannot
#: interpret.
#:
#: ``carry_unreadable`` is what makes that sentence true: ``g`` and ``s`` are
#: declared keys, and the passthrough excludes every declared key by
#: construction, so without it a malformed section would be dropped on the way
#: in. See :meth:`Field.unread`.
_A_DICT_OR_NOTHING = Optionality(
    absent=lambda raw: not isinstance(raw, dict),
    omit=lambda value: value is None,
    carry_unreadable=True,
)
_A_LIST_OR_NOTHING = Optionality(
    absent=lambda raw: not isinstance(raw, list),
    omit=lambda value: not value,
    carry_unreadable=True,
)

#: ``e``: WGS84 is 0 (the default, so never written) and the FAI sphere 1, an
#: integer a producer may have written as a string.
EARTH_MODEL_WIRE = {EarthModel.WGS84: 0, EarthModel.FAI_SPHERE: 1}
_EARTH_MODEL = wire_int_codec(EARTH_MODEL_WIRE)

#: The competition shape, in the key order tools.xcontest.org emits.
QR_TASK_SHAPE = Shape(
    QRCodeTask,
    (
        Value("goal", "g", shape_codec(QR_GOAL_SHAPE), _A_DICT_OR_NOTHING),
        Value("sss", "s", shape_codec(QR_SSS_SHAPE), _A_DICT_OR_NOTHING),
        Value(
            "turnpoints",
            "t",
            list_codec(shape_codec(QR_TURNPOINT_SHAPE)),
            _A_LIST_OR_NOTHING,
        ),
        _CompetitionTaskType(),
        _TakeoffTimes(),
        Value("earth_model", "e", _EARTH_MODEL, _NON_DEFAULT_EARTH_MODEL),
        Value("version", "version", INTEGER, DEFAULTED),
    ),
    ext_key=QR_EXTENSIONS_KEY,
)

#: The simplified XC/Waypoints shape: a task type, a version, and a route.
QR_WAYPOINTS_TASK_SHAPE = Shape(
    QRCodeTask,
    (
        Discriminator("T", "W", "task_type", TaskType.WAYPOINTS),
        Value("version", "V", INTEGER, DEFAULTED),
        Value(
            "turnpoints",
            "t",
            list_codec(shape_codec(QR_WAYPOINT_TURNPOINT_SHAPE)),
            _A_LIST_OR_NOTHING,
        ),
    ),
    ext_key=QR_EXTENSIONS_KEY,
)

#: Every key either of this format's two shapes defines. What a carried
#: unknown key may not occupy when a task crosses into this format, and what
#: the parser subtracts the full format's keys from to recognize this one. It
#: was computed twice, in each of those places.
QR_FORMAT_KEYS = QR_TASK_SHAPE.keys | QR_WAYPOINTS_TASK_SHAPE.keys
