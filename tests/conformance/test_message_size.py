"""No refusal grows with the input it refuses.

A server that hands a parse error to its client must not answer a megabyte
with a megabyte. The cases here are every scalar either format reads, a key,
and the number of issues a task can have.
"""

import json
from typing import Any

import pytest

from pyxctsk import InvalidFormatError, TaskValidationError, parse_task
from pyxctsk.model.json_io import MAX_NESTING
from pyxctsk.qrcode.encoding import encode_num
from tests.conformance._support import (
    BASE_TASK,
    FULL_SCALAR_PATHS,
    QR_SCALAR_PATHS,
    mutated,
    qr_payload,
    task_json,
)

#: Long enough that a message repeating it in full is unmistakable.
_LONG = 100_000

#: The longest message a refusal may raise: a path, a sentence and a value cut
#: to ``pyxctsk.exceptions.ECHO_LIMIT``. Nowhere near :data:`_LONG`.
_LONGEST_MESSAGE = 300


#: What a scalar is handed that is far too much, by the name its case goes by.
_OVERSIZED = {"text": "x" * _LONG, "digits": "7" * 4000, "list": ["x"] * _LONG}

#: The oversized values each format reads rather than refuses: a name or a
#: description of any length is one, and digits spell a version, which
#: validation then reports as unknown. Everything else must be refused.
_FULL_READS_OVERSIZED = {
    (("version",), "digits"),
    (("turnpoints", 0, "waypoint", "name"), "text"),
    (("turnpoints", 0, "waypoint", "name"), "digits"),
    (("turnpoints", 0, "waypoint", "description"), "text"),
    (("turnpoints", 0, "waypoint", "description"), "digits"),
}
_QR_READS_OVERSIZED = {
    (("version",), "digits"),
    (("t", 0, "n"), "text"),
    (("t", 0, "n"), "digits"),
    (("t", 0, "d"), "text"),
    (("t", 0, "d"), "digits"),
}


def _oversized(
    paths: list[tuple[Any, ...]], read: set[tuple[tuple[Any, ...], str]], refused: bool
) -> list[Any]:
    """The (path, value) cases a format refuses, or the ones it reads."""
    return [
        pytest.param(path, raw, id=f"{path}-{kind}")
        for path in paths
        for kind, raw in _OVERSIZED.items()
        if ((path, kind) in read) is not refused
    ]


class TestNoMessageGrowsWithItsInput:
    """A refusal repeats at most a few characters of what it refused.

    A 500 kB ``taskType`` came back as a 500 091-character message, because
    ``Enum``'s own error, the QR ``z`` check and the time-of-day error each
    spelled the value themselves, past the limit the number codecs kept. A
    server that hands a parse error to its client then answers a megabyte
    with a megabyte.
    """

    @pytest.mark.parametrize(
        ("path", "raw"),
        _oversized(
            [*FULL_SCALAR_PATHS, ("sss", "timeGates", 0), ("goal", "deadline")],
            _FULL_READS_OVERSIZED,
            refused=True,
        ),
    )
    def test_a_full_format_refusal_is_short(self, path, raw):
        """Every scalar the full format reads, handed far too much."""
        with pytest.raises(InvalidFormatError) as raised:
            parse_task(mutated(BASE_TASK, path, raw))

        assert len(str(raised.value)) < _LONGEST_MESSAGE

    @pytest.mark.parametrize(
        ("path", "raw"),
        _oversized(
            [*QR_SCALAR_PATHS, ("s", "g", 0), ("g", "d")],
            _QR_READS_OVERSIZED,
            refused=True,
        ),
    )
    def test_a_qr_refusal_is_short(self, path, raw):
        """Every scalar the compact format reads, handed far too much."""
        text = "XCTSK:" + mutated(qr_payload(), path, raw)

        with pytest.raises(InvalidFormatError) as raised:
            parse_task(text)

        assert len(str(raised.value)) < _LONGEST_MESSAGE

    @pytest.mark.parametrize(
        ("path", "raw"),
        _oversized(FULL_SCALAR_PATHS, _FULL_READS_OVERSIZED, refused=False),
    )
    def test_what_the_full_format_reads_oversized_is_named(self, path, raw):
        """A long name is a name, and a long version a version to validate."""
        assert parse_task(mutated(BASE_TASK, path, raw)).turnpoints

    @pytest.mark.parametrize(
        ("path", "raw"),
        _oversized(QR_SCALAR_PATHS, _QR_READS_OVERSIZED, refused=False),
    )
    def test_what_the_qr_format_reads_oversized_is_named(self, path, raw):
        """The same five, in the compact format's spelling."""
        assert parse_task("XCTSK:" + mutated(qr_payload(), path, raw)).turnpoints

    @pytest.mark.parametrize("value", [1e999, "\ud800"], ids=["overflow", "surrogate"])
    @pytest.mark.parametrize(
        "inside", [(), ("turnpoints", 0, "waypoint")], ids=["root", "nested"]
    )
    def test_a_long_unknown_key_is_not_repeated_in_the_path(self, inside, value):
        """A key is input too: 500 kB of one came back whole as the location."""
        data = json.loads(json.dumps(BASE_TASK))
        target = data
        for step in inside:
            target = target[step]
        target["k" * _LONG] = "placeholder"
        document = json.dumps(data).replace(
            '"placeholder"', "1e999" if value == 1e999 else '"\\ud800"'
        )

        for payload in (document, "XCTSK:" + document):
            with pytest.raises(InvalidFormatError) as raised:
                parse_task(payload)
            assert len(str(raised.value)) < _LONGEST_MESSAGE

    def test_a_path_through_many_long_keys_is_not_repeated_in_full(self):
        """Each key is cut, and 99 cut keys in a row were still 4 000 characters."""
        inner = "1e999"
        for _ in range(MAX_NESTING - 1):
            inner = '{"' + "k" * 500 + '": ' + inner + "}"
        document = json.dumps(BASE_TASK)[:-1] + ', "deep": ' + inner + "}"

        for payload in (document, "XCTSK:" + document):
            with pytest.raises(InvalidFormatError, match="expected a finite") as raised:
                parse_task(payload)
            assert len(str(raised.value)) < _LONGEST_MESSAGE

    def test_a_strict_refusal_does_not_grow_with_the_turnpoints(self):
        """One issue per turnpoint: 29 900 of them were 2.9 MB of message."""
        data = json.loads(task_json())
        data["turnpoints"] = [
            dict(data["turnpoints"][1], radius=radius)
            for radius in (-1, 25_000_000)
            for _ in range(1000)
        ]

        with pytest.raises(TaskValidationError) as raised:
            parse_task(json.dumps(data), strict=True)

        assert len(raised.value.issues) >= 2000
        assert len(str(raised.value)) < 1000

    def test_a_z_of_too_many_numbers_is_not_repeated_in_full(self):
        """A megabyte polyline came back whole behind "got 349525:"."""
        payload = qr_payload()
        payload["t"][0]["z"] = encode_num(1) * _LONG

        text = "XCTSK:" + json.dumps(payload)

        with pytest.raises(InvalidFormatError, match="must hold 3 or 4") as raised:
            parse_task(text)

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
            lambda d: d["goal"].update(finishAltitude=int("9" * 300)),
        ],
        ids=["version", "radius", "negative-radius", "extension-id", "finish"],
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
            parse_task(mutated(BASE_TASK, ("taskType",), "RACE"))
