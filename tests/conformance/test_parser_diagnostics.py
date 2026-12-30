"""Parser-diagnostic regressions discovered by the conformance audits.

Derived from the Competition Interfaces and FAI S7F conformance audits under
docs/arch-review/. Each test retains its original diagnostic provenance.
"""

import json
import math
from typing import Any

import pytest

from pyxctsk import (
    DistanceReport,
    GoalType,
    InvalidFormatError,
    MalformedPayloadError,
    Task,
    TaskValidationError,
    UnmeasurableRouteError,
    parse_task,
    render_task,
)
from pyxctsk.qrcode.encoding import encode_num, encode_waypoint_turnpoint
from tests.conformance._support import BASE_TASK, task_json


def _raw_json(raw: str) -> str:
    """Spell a case the way the document writes it: a number bare, a string quoted."""
    return raw if raw[0] in "N1" else f'"{raw}"'


def _mutated(doc: Any, path: tuple[Any, ...], value: Any) -> str:
    """Return ``doc`` as JSON with the value at ``path`` replaced."""
    data = json.loads(json.dumps(doc))
    target = data
    for step in path[:-1]:
        target = target[step]
    target[path[-1]] = value
    return json.dumps(data)


def _qr_payload() -> dict[str, Any]:
    """The base task in the compact format, as a decoded JSON object."""
    url = parse_task(task_json()).to_qr_code_task().to_string()
    payload: dict[str, Any] = json.loads(url[len("XCTSK:") :])
    return payload


#: Wire values of every kind a scalar row can be handed by mistake: a JSON
#: boolean, the non-finite numbers Python's ``json`` reads, a number spelled as
#: a string, a number where text belongs, text UTF-8 cannot carry, containers.
_JUNK = [
    True,
    "inf",
    "nan",
    float("inf"),
    float("nan"),
    "46",
    123,
    "\ud800",
    [],
    {},
    1e9,
    10**400,
    " 7 ",
    "\u0663",
]

_FULL_SCALAR_PATHS = [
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

_QR_SCALAR_PATHS = [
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


def _survives_every_output(task: Task) -> None:
    """Render every text format and the distance report, as the CLI would.

    A scalar may be well-formed and still describe a task its earth cannot
    hold: a 10^9 m takeoff radius reads, measures (the takeoff is not touched,
    ADR 0002), and has no outline to draw. Only a drawing may refuse it, with
    ``UnmeasurableRouteError``, which the CLI reports; it used to be a ring of
    points nowhere near the cylinder. Nothing else may escape.
    """
    for fmt in ("json", "qrcode-json"):
        render_task(task, fmt)
    for drawing in ("kml", "geojson"):
        try:
            render_task(task, drawing)
        except UnmeasurableRouteError:
            pass
    report = DistanceReport.from_task(task)
    report.as_text()
    json.dumps(report.as_dict(), allow_nan=False)


class TestAMalformedScalarIsRefusedWhereItIsRead:
    """A bad scalar is a ``MalformedPayloadError`` naming its path, at read.

    The field table checked containers and trusted scalars, so a value of the
    wrong kind parsed and failed wherever it was first used: a traceback from
    the planar solver, the text report or the UTF-8 writer, or (for a JSON
    ``true`` read as the number one) a silent wrong distance. Each test below
    is one of the reproductions recorded in the 2026-10-02 review's C1 card.
    """

    @pytest.mark.parametrize("raw", ["inf", float("inf"), float("nan")])
    def test_a_non_finite_radius_names_where(self, raw):
        """It used to escape every command as ``OverflowError``."""
        with pytest.raises(InvalidFormatError, match=r"turnpoints\[0\]\.radius"):
            parse_task(_mutated(BASE_TASK, ("turnpoints", 0, "radius"), raw))

    def test_a_boolean_latitude_is_not_one_degree(self):
        """``true`` was read as 1°N and measured, 4 996 km, exit 0."""
        doc = _mutated(BASE_TASK, ("turnpoints", 1, "waypoint", "lat"), True)

        with pytest.raises(InvalidFormatError, match=r"turnpoints\[1\]\.waypoint"):
            parse_task(doc)

    def test_a_latitude_spelled_as_a_string_is_a_number(self):
        """The spelling Burnair uses for a radius, read the same way.

        It used to parse, keep the string, and raise ``TypeError`` from the
        planar projection the first time a distance was asked for.
        """
        doc = _mutated(BASE_TASK, ("turnpoints", 1, "waypoint", "lat"), "46.6")

        task = parse_task(doc)

        assert task.turnpoints[1].waypoint.lat == 46.6
        _survives_every_output(task)

    @pytest.mark.parametrize("raw", [95, -90.5])
    def test_a_latitude_off_the_earth_is_refused(self, raw):
        """It reached the solver's ``assert`` instead (C4's reproduction)."""
        doc = _mutated(BASE_TASK, ("turnpoints", 1, "waypoint", "lat"), raw)

        with pytest.raises(InvalidFormatError, match="latitude"):
            parse_task(doc)

    def test_a_numeric_name_is_refused(self):
        """``distances --format text`` raised ``Unknown format code 's'``."""
        doc = _mutated(BASE_TASK, ("turnpoints", 1, "waypoint", "name"), 123)

        with pytest.raises(InvalidFormatError, match="expected a string"):
            parse_task(doc)

    def test_a_name_utf8_cannot_carry_is_refused(self):
        """A lone surrogate parsed and broke ``convert`` with UnicodeEncodeError."""
        doc = _mutated(BASE_TASK, ("turnpoints", 1, "waypoint", "name"), "\ud800")

        with pytest.raises(InvalidFormatError, match=r"waypoint\.name"):
            parse_task(doc)

    @pytest.mark.parametrize("raw", ["\\ud800", "NaN", "1e999"])
    def test_an_unknown_key_cannot_hold_what_json_cannot_write(self, raw):
        """Passthrough carried it unchecked; ``convert`` then crashed or wrote ``NaN``."""
        payload = task_json()[:-1] + f', "x": {_raw_json(raw)}}}'

        with pytest.raises(InvalidFormatError, match=r"\bx\b"):
            parse_task(payload)

    def test_an_xctsk_url_with_an_unwritable_unknown_key_is_refused(self):
        """The QR path reaches the same ``load_json``."""
        with pytest.raises(InvalidFormatError, match=r"x2"):
            parse_task('XCTSK:{"v":2,"t":1,"x2":NaN}')

    def test_nesting_the_decoder_cannot_read_is_refused(self):
        """It escaped ``convert`` as ``RecursionError``."""
        with pytest.raises(InvalidFormatError, match="nested"):
            parse_task("[" * 100_000 + "]" * 100_000)

    @pytest.mark.parametrize("raw", ["NaN", "1e999", '"\\ud800"'])
    def test_a_bare_value_json_cannot_write_says_why(self, raw):
        """It decodes, so it is JSON: the refusal is the reason, not "invalid format"."""
        with pytest.raises(
            InvalidFormatError, match="looks like JSON, but it was refused"
        ):
            parse_task(raw)

    def test_a_model_built_in_code_is_refused_on_the_way_out(self):
        """The model does not validate on construction, so the renderer refuses."""
        task = Task.from_dict(json.loads(task_json()) | {"x": math.nan})

        with pytest.raises(MalformedPayloadError) as caught:
            render_task(task, "json")
        assert caught.value.path == "x"

    def test_a_str_holding_a_lone_surrogate_is_refused(self):
        """``data.encode("utf-8")`` escaped as ``UnicodeEncodeError``."""
        with pytest.raises(InvalidFormatError):
            parse_task('{"x": "\ud800"}')

    def test_a_version_spelled_as_a_string_is_the_version(self):
        """``--strict`` said "defines version 1, the task declares 1"."""
        task = parse_task(task_json(version="1"), strict=True)

        assert task.version == 1

    def test_a_version_written_as_a_double_is_the_version(self):
        """A producer holding a double writes ``1.0``; it read before C1."""
        task = parse_task(task_json(version=1.0), strict=True)

        assert task.version == 1
        assert '"version":1,' in task.to_json()

    def test_a_qr_wire_integer_written_as_a_double_is_read(self):
        """The QR goal ``t`` accepted ``2.0`` before C1, as ``CYLINDER``."""
        payload = _qr_payload()
        payload["g"] = {"t": 2.0}

        task = parse_task("XCTSK:" + json.dumps(payload))

        assert task.goal is not None
        assert task.goal.type is GoalType.CYLINDER

    def test_an_unknown_qr_task_type_is_refused(self):
        """S1: ``"taskType": "FOO"`` was re-written as ``CLASSIC``, value lost.

        The full format refuses the same value as not a valid ``TaskType``.
        """
        payload = _qr_payload()
        payload["taskType"] = "FOO"

        with pytest.raises(InvalidFormatError, match="'FOO' is not a valid TaskType"):
            parse_task("XCTSK:" + json.dumps(payload))

    @pytest.mark.parametrize(
        ("lat", "radius"), [(95, 400), (46.5, 10**400), (46.5, -(10**400))]
    )
    def test_a_qr_coordinate_string_is_held_to_the_same_rules(self, lat, radius):
        """``z`` decodes four numbers, and they are the full format's four.

        A polyline can carry an integer of any size, so a radius of 10**400
        parsed and raised ``OverflowError`` from ``distances``.
        """
        payload = _qr_payload()
        payload["t"][0]["z"] = encode_waypoint_turnpoint(8.0, lat, 1000) + encode_num(
            radius
        )

        with pytest.raises(InvalidFormatError, match=r"t\[0\]\.z"):
            parse_task("XCTSK:" + json.dumps(payload))

    def test_a_qr_number_longer_than_32_bits_names_where(self):
        """``~`` * 400 passed the decoder and overflowed dividing it by 1e5."""
        payload = _qr_payload()
        payload["t"][0]["z"] = "~" * 400 + "????"

        with pytest.raises(InvalidFormatError, match=r"t\[0\]\.z: number 0"):
            parse_task("XCTSK:" + json.dumps(payload))

    @pytest.mark.parametrize("path", _FULL_SCALAR_PATHS, ids=str)
    @pytest.mark.parametrize("raw", _JUNK, ids=repr)
    def test_every_full_format_scalar_is_refused_or_safe(self, path, raw):
        """No scalar the full format reads can fail after it was read."""
        try:
            task = parse_task(_mutated(BASE_TASK, path, raw))
        except InvalidFormatError:
            return
        _survives_every_output(task)

    @pytest.mark.parametrize("path", _QR_SCALAR_PATHS, ids=str)
    @pytest.mark.parametrize("raw", _JUNK, ids=repr)
    def test_every_qr_scalar_is_refused_or_safe(self, path, raw):
        """No scalar the compact format reads can fail after it was read."""
        try:
            task = parse_task("XCTSK:" + _mutated(_qr_payload(), path, raw))
        except InvalidFormatError:
            return
        _survives_every_output(task)

    @pytest.mark.parametrize(
        ("path", "raw", "message"),
        [
            (
                ("sss", "timeGates"),
                ["12:00Z"],
                r"sss\.timeGates\[0\]: invalid time '12:00Z': expected HH:MM:SSZ$",
            ),
            (
                ("goal", "deadline"),
                "25:00:00Z",
                r"goal\.deadline: invalid time '25:00:00Z': "
                r"hour must be between 0 and 23$",
            ),
            (
                ("goal", "deadline"),
                5,
                r"goal\.deadline: invalid time 5: expected HH:MM:SSZ$",
            ),
        ],
    )
    def test_a_bad_time_says_so_once(self, path, raw, message):
        """S4: one message style, where it read ``invalid time: 'Invalid…'``.

        An hour out of range came from a bare ``ValueError`` in a different
        style, and a number leaked ``'int' object has no attribute``.
        """
        with pytest.raises(InvalidFormatError, match=message):
            parse_task(_mutated(BASE_TASK, path, raw))

    @pytest.mark.parametrize("raw", [0, "0", 0.0, None])
    def test_a_qr_turnpoint_type_of_zero_is_no_type_however_spelled(self, raw):
        """S10: ``"t": "0"`` was refused while ``"t": 0`` read as no type.

        Every other wire integer reads a numeric string since C1.
        """
        payload = _qr_payload()
        payload["t"][1]["t"] = raw

        task = parse_task("XCTSK:" + json.dumps(payload))

        assert task.turnpoints[1].type is None

    def test_a_qr_turnpoint_type_spelled_as_a_string_is_the_type(self):
        """S10: ``"2"`` is the SSS, as ``"2"`` is the SSS type in ``s.t``."""
        payload = _qr_payload()
        payload["t"][1]["t"] = "2"

        task = parse_task("XCTSK:" + json.dumps(payload))

        assert task.turnpoints[1].type == "SSS"

    @pytest.mark.parametrize("raw", [True, "x", 9])
    def test_a_qr_turnpoint_type_that_is_not_one_is_still_refused(self, raw):
        """S10: reading ``"0"`` as no type does not make junk no type."""
        payload = _qr_payload()
        payload["t"][1]["t"] = raw

        with pytest.raises(InvalidFormatError, match=r"t\[1\]\.t"):
            parse_task("XCTSK:" + json.dumps(payload))


class TestAPolylineIsReadOnlyIfItIsOne:
    """A QR ``z`` that is not a polyline is refused at ``t[i].z``, not decoded.

    The decoder read any character as a number and dropped an unterminated
    final one, so the only check left to its caller (three numbers or four)
    passed on garbage. Each test is a reproduction from the 2026-10-02
    review's C3 card.
    """

    def test_junk_is_not_a_turnpoint_in_the_gulf_of_guinea(self):
        """``"1234"`` was read as lat -0.0001, lon 0.00009, radius -11."""
        payload = _qr_payload()
        payload["t"][0]["z"] = "1234"

        with pytest.raises(
            InvalidFormatError, match=r"t\[0\]\.z: '1' at index 0 is not a polyline"
        ):
            parse_task("XCTSK:" + json.dumps(payload))

    def test_a_truncated_competition_turnpoint_is_not_a_waypoint(self):
        """Losing the radius's last character read it as radius 0, exit 0."""
        payload = _qr_payload()
        payload["t"][1]["z"] = "_d{r@_fn~Go}@_"  # the card's: "X" lost from the end

        with pytest.raises(
            InvalidFormatError, match=r"t\[1\]\.z: .*number is unterminated"
        ):
            parse_task("XCTSK:" + json.dumps(payload))

    @pytest.mark.parametrize("raw", [["?", "?", "?"], 5])
    def test_a_z_that_is_not_a_string_is_refused(self, raw):
        """``["?", "?", "?"]`` iterated like a string: a turnpoint at 0°N 0°E.

        And ``5`` leaked ``'int' object is not iterable``.
        """
        payload = _qr_payload()
        payload["t"][0]["z"] = raw

        with pytest.raises(InvalidFormatError, match=r"t\[0\]\.z: expected a string"):
            parse_task("XCTSK:" + json.dumps(payload))


#: Long enough that a message repeating it in full is unmistakable.
_LONG = 100_000

#: The longest message a refusal may raise: a path, a sentence and a value cut
#: to ``pyxctsk.exceptions.ECHO_LIMIT``. Nowhere near :data:`_LONG`.
_LONGEST_MESSAGE = 300


class TestNoMessageGrowsWithItsInput:
    """A refusal repeats at most a few characters of what it refused.

    A 500 kB ``taskType`` came back as a 500 091-character message, because
    ``Enum``'s own error, the QR ``z`` check and the time-of-day error each
    spelled the value themselves, past the limit the number codecs kept. A
    server that hands a parse error to its client then answers a megabyte
    with a megabyte.
    """

    @pytest.mark.parametrize(
        "path",
        [*_FULL_SCALAR_PATHS, ("sss", "timeGates", 0), ("goal", "deadline")],
        ids=str,
    )
    @pytest.mark.parametrize(
        "raw", ["x" * _LONG, "7" * 4000, ["x"] * _LONG], ids=["text", "digits", "list"]
    )
    def test_a_full_format_refusal_is_short(self, path, raw):
        """Every scalar the full format reads, handed far too much."""
        try:
            parse_task(_mutated(BASE_TASK, path, raw))
        except InvalidFormatError as exc:
            assert len(str(exc)) < _LONGEST_MESSAGE

    @pytest.mark.parametrize(
        "path", [*_QR_SCALAR_PATHS, ("s", "g", 0), ("g", "d")], ids=str
    )
    @pytest.mark.parametrize(
        "raw", ["x" * _LONG, "7" * 4000, ["x"] * _LONG], ids=["text", "digits", "list"]
    )
    def test_a_qr_refusal_is_short(self, path, raw):
        """Every scalar the compact format reads, handed far too much."""
        try:
            parse_task("XCTSK:" + _mutated(_qr_payload(), path, raw))
        except InvalidFormatError as exc:
            assert len(str(exc)) < _LONGEST_MESSAGE

    def test_a_z_of_too_many_numbers_is_not_repeated_in_full(self):
        """A megabyte polyline came back whole behind "got 349525:"."""
        payload = _qr_payload()
        payload["t"][0]["z"] = encode_num(1) * _LONG

        with pytest.raises(InvalidFormatError, match="must hold 3 or 4") as raised:
            parse_task("XCTSK:" + json.dumps(payload))

        assert len(str(raised.value)) < _LONGEST_MESSAGE

    @pytest.mark.parametrize(
        "mutate",
        [
            lambda d: d.update(version=int("7" * 4000)),
            lambda d: d["turnpoints"][0].update(radius=1e308),
            lambda d: d["turnpoints"][0].update(radius=-1e308),
            lambda d: (
                d.update(extensions=[{"id": "ACME"}]),
                d["turnpoints"][0].update(extensions=[{"id": "x" * _LONG}]),
            ),
        ],
        ids=["version", "radius", "negative-radius", "extension-id"],
    )
    def test_a_strict_refusal_is_short(self, mutate):
        """A validation issue repeats a value too: a 309-digit radius, an id."""
        data = json.loads(task_json())
        mutate(data)

        with pytest.raises(TaskValidationError) as raised:
            parse_task(json.dumps(data), strict=True)

        assert len(str(raised.value)) < _LONGEST_MESSAGE

    def test_a_short_value_is_still_repeated_whole(self):
        """The limit cuts the megabyte, not the word."""
        with pytest.raises(InvalidFormatError, match="'RACE' is not a valid TaskType"):
            parse_task(_mutated(BASE_TASK, ("taskType",), "RACE"))
