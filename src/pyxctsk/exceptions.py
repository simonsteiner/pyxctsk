"""Custom exceptions for the pyxctsk package.

This module defines the exception hierarchy for pyxctsk, including errors for empty input, invalid formats, and time parsing issues.
"""

from collections.abc import Sequence
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from .model.validation import ValidationIssue

#: What to install for QR *image* handling, named once. Two modules tell a user
#: this (:mod:`pyxctsk.parser` when an image cannot be read and
#: :mod:`pyxctsk.qrcode.image` when one cannot be written), and it lives here
#: beside :class:`MissingQRCodeSupportError`, the error that reports it, rather
#: than being spelled out at each site. The spelling matters: the message used
#: to name the ``web`` extra, which is flask.
QR_EXTRA_INSTALL = "pyxctsk[qr]"

#: What to install for the task service client, for the same reason:
#: :class:`MissingXContestSupportError` names it.
XCONTEST_EXTRA_INSTALL = "pyxctsk[xcontest]"

#: Longest piece of input repeated in a message; a 5 000-digit altitude is not
#: worth repeating back in full, and a megabyte of text where a name was
#: expected is not either.
ECHO_LIMIT = 40

#: How many issues :class:`TaskValidationError` spells out in its message. A
#: task can break one rule at every turnpoint, so a message that listed them
#: all grew with the task: 29 900 turnpoints gave 2.9 MB of it.
ISSUES_SHOWN = 5


#: Longest path a :class:`MalformedPayloadError` spells in its message. Each
#: key in one is cut to :data:`ECHO_LIMIT`, but a document may nest a hundred
#: deep: 99 objects under long keys gave a path of 4 000 characters. Three cut
#: keys fit; of a longer path the end is kept, which names the value.
PATH_LIMIT = 120


def shorten(text: str) -> str:
    """Cut a piece of input to :data:`ECHO_LIMIT` characters for a message.

    Args:
        text: What the input held, already spelled.

    Returns:
        str: The text, whole when it has at most :data:`ECHO_LIMIT`
        characters, else the start of it ending in ``...``.
    """
    return text if len(text) <= ECHO_LIMIT else text[: ECHO_LIMIT - 3] + "..."


def echo(value: object) -> str:
    """Spell a refused value for a message: its ``repr``, cut to a fixed length.

    Every message that repeats what the input held goes through here or
    through :func:`shorten`, so none grows with its input. They live in this
    leaf module because the errors defined here spell their own messages, and
    every other module may import them.

    Args:
        value: What was refused.

    Returns:
        str: Its ``repr`` through :func:`shorten`. An integer Python will not
        spell (more than 4 300 digits, which only a task built in code can
        hold) is named by its type.
    """
    try:
        text = repr(value)
    except ValueError:  # int -> str past sys.get_int_max_str_digits()
        kind = type(value).__name__
        article = "an" if kind[:1] in ("a", "e", "i", "o", "u") else "a"
        return f"{article} {kind} too long to spell"
    return shorten(text)


class pyXCTSKError(Exception):
    """Base exception for all pyxctsk errors."""

    pass


class EmptyInputError(pyXCTSKError):
    """Raised when input data is empty."""

    pass


class InvalidFormatError(pyXCTSKError):
    """Raised when input format is invalid."""

    pass


class TaskValidationError(pyXCTSKError):
    """Raised when a task breaks the spec's structural rules.

    Distinct from :class:`InvalidFormatError`: the input parsed fine, but the
    turnpoints it describes are not a well-formed task.

    The whole point of a named rule is that a caller can react to a specific
    violation without matching on the English message, so this is typed:
    ``except TaskValidationError as e: e.issues[0].rule`` type-checks. The
    import is under ``TYPE_CHECKING`` because the cycle it avoids is a runtime
    one, through ``model/__init__``: ``validation`` imports :func:`echo` from
    this module, so this module cannot import ``validation`` back.

    The message spells out the first :data:`ISSUES_SHOWN` issues and counts
    the rest, so it does not grow with the task; ``issues`` holds them all.

    Attributes:
        issues: One :class:`~pyxctsk.model.validation.ValidationIssue` per
            violated rule, each naming the rule it broke.
    """

    def __init__(self, issues: Sequence["ValidationIssue"]):
        """Initialize with the list of structural violations."""
        self.issues: list[ValidationIssue] = list(issues)
        shown = [str(issue) for issue in self.issues[:ISSUES_SHOWN]]
        more = len(self.issues) - len(shown)
        if more:
            shown.append(f"and {more} more")
        super().__init__("; ".join(shown))


class MissingQRCodeSupportError(pyXCTSKError, ImportError):
    """Raised when QR code image handling is asked for without its dependencies.

    Both bases are load-bearing. ``pyXCTSKError`` puts it in this library's
    hierarchy, so the CLI's ``except (pyXCTSKError, OSError)`` reports it as a
    user-facing error rather than letting a traceback out, which it did once
    that catch was narrowed from a bare ``except Exception``. ``ImportError``
    keeps every existing ``except ImportError`` around
    :func:`~pyxctsk.generate_qrcode_image` working, since that is the type it
    has always raised.

    Reading a QR image without the dependencies already reported itself
    properly, through :class:`InvalidFormatError`; this is the writing half.
    """


class TooFewTurnpointsError(pyXCTSKError, ValueError):
    """Raised when a task has too few turnpoints to have a distance at all.

    Both bases are load-bearing, for the reason
    :class:`MissingQRCodeSupportError` states: ``pyXCTSKError`` puts it in this
    library's hierarchy, and ``ValueError`` keeps every existing
    ``except ValueError`` working, since that is the type it has always raised.

    It was raised from ``distance/report.py`` and descended from ``ValueError``
    alone, so it was the one library error outside the hierarchy, and the CLI
    paid for it directly, in two commands with two different catch tuples
    (``except (pyXCTSKError, OSError)`` for ``convert``, the same plus this for
    ``distances``). A sixth library error would have meant editing ``cli.py``.
    """


class MalformedPayloadError(pyXCTSKError, ValueError):
    """Raised when a payload is JSON of the wrong shape for the format.

    The one error reading a task raises, from either format, whatever went
    wrong inside it; writing JSON raises it too, for a value no JSON document
    can carry. The field tables check wire types, and every failure carries
    where it happened.

    Attributes:
        reason: What was wrong, without the location.
        path: Where, as keys and indices from the payload's root (e.g.
            ``turnpoints[0].waypoint``), or empty for the root itself. Whole
            here; the message spells its last :data:`PATH_LIMIT` characters.
    """

    def __init__(self, reason: str, path: str = ""):
        """Initialize with a reason and the path it applies to."""
        self.reason = reason
        self.path = path
        shown = path if len(path) <= PATH_LIMIT else "..." + path[3 - PATH_LIMIT :]
        super().__init__(f"{shown}: {reason}" if path else reason)

    def inside(self, segment: str) -> "MalformedPayloadError":
        """The same error, seen from one level further out.

        Args:
            segment: The key, or ``[i]`` index, holding the value this error
                is about.

        Returns:
            A new error whose path starts with ``segment``.
        """
        if not self.path:
            path = segment
        elif self.path.startswith("["):
            path = segment + self.path
        else:
            path = f"{segment}.{self.path}"
        return MalformedPayloadError(self.reason, path)


class NotJsonError(MalformedPayloadError):
    """Raised when a payload does not decode as JSON at all.

    Told apart from its parent so a caller can say whether the text was JSON
    that held a value no JSON document can carry, or not JSON in the first
    place.
    """


class MismatchedRouteError(pyXCTSKError, ValueError):
    """Raised when a route is paired with a task it was not flown for.

    ``MeasuredTask`` exists to make that pairing unrepresentable, and its
    constructor is public, so it is where the check lives: one route point per
    turnpoint, each inside its turnpoint's cylinder, measured on the task's
    earth model. ``ValueError`` is kept
    for the reason :class:`TooFewTurnpointsError` states.
    """


class UnmeasurableRouteError(pyXCTSKError):
    """Raised when a task's geometry cannot be measured on its earth.

    Two owners raise it, each for the one thing it knows. S7F §7.1.2 solves a
    route in one Transverse Mercator plane centred on the task area, and
    :class:`~pyxctsk.distance.plane.LocalPlane` is the only way into or out of
    it: a point a quarter of the globe from the plane's central meridian has
    no finite planar image, and a planar point thousands of kilometres out has
    no finite way back. And a cylinder reaching past
    the far side of the earth has no boundary at all, which
    :func:`~pyxctsk.distance.earth.geodesic_destination` refuses wherever a
    point is placed on one: a route point snapped onto it, its outline, a
    goal line's end.

    It is not a ``ValueError``: unlike :class:`TooFewTurnpointsError` it has
    no earlier type to stay compatible with.
    """


class InvalidTimeOfDayError(pyXCTSKError, ValueError):
    """Raised when a time of day is not one.

    Both of ``TimeOfDay``'s refusals raise it (a spelling that is not
    ``HH:MM:SSZ``, and a field out of range) in one wording. The second used
    to be a bare ``ValueError``, so ``ValueError`` is kept for the reason
    :class:`TooFewTurnpointsError` states.

    Attributes:
        time_str: The value that is not a time, as it arrived (usually a
            string, but whatever the wire carried for one that is not). The
            message repeats it through :func:`echo`, so cut short when long.
        reason: Why it is not one. Defaults to the spelling, the one reason
            the parser has.
    """

    def __init__(self, time_str: object, reason: str = "expected HH:MM:SSZ"):
        """Initialize with the value that is not a time, and why."""
        self.time_str = time_str
        self.reason = reason
        super().__init__(f"invalid time {echo(time_str)}: {reason}")


class MissingXContestSupportError(pyXCTSKError, ImportError):
    """Raised when the task service client is asked for without ``requests``.

    The ``xcontest`` extra installs it. Both bases are there for the reason
    :class:`MissingQRCodeSupportError` states: this is the same state, an
    optional feature whose dependency is absent.
    """


class XContestError(pyXCTSKError):
    """Raised when XContest's task service does not do what it was asked.

    One error for every way a request ends without the answer: the service was
    not reached, it answered with a refusal, or its answer was not what the
    endpoint is documented to send. A caller tells them apart by
    :attr:`status_code`, never by the message.

    Attributes:
        status_code: The HTTP status the service answered with, or ``None``
            when it never answered (no connection, a timeout) or the request
            could not be sent at all.
        body: The text of the answer, empty when there was none.
    """

    def __init__(self, message: str, status_code: int | None = None, body: str = ""):
        """Initialize with a message, and the answer if there was one."""
        self.status_code = status_code
        self.body = body
        super().__init__(message)


class TaskNotFoundError(XContestError):
    """Raised when the task service holds no task under a task code.

    The one refusal a caller reacts to by name: a mistyped code and a code
    that has expired (the service keeps one for a month) both end here.

    Attributes:
        task_code: The code, or task hash, that was asked for.
    """

    def __init__(self, task_code: str, body: str = ""):
        """Initialize with the code the service does not know."""
        self.task_code = task_code
        super().__init__(f"no task with code {task_code!r}", 404, body)
