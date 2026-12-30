"""Tests for what the errors say: how much of the input a message repeats."""

import pytest

from pyxctsk import MalformedPayloadError, TaskValidationError
from pyxctsk.exceptions import ECHO_LIMIT, ISSUES_SHOWN, PATH_LIMIT, echo, shorten
from pyxctsk.model.validation import ValidationIssue, ValidationRule


class TestARefusedValueIsEchoedShort:
    """One rule for repeating input in a message, in the leaf every module imports."""

    def test_a_short_value_is_its_repr(self):
        """Quotes included, so ``'5'`` and ``5`` stay apart."""
        assert echo("RACE") == "'RACE'"
        assert echo(5) == "5"

    def test_a_long_value_is_cut_to_the_limit(self):
        """And says it was cut."""
        cut = echo("x" * 1_000_000)

        assert len(cut) == ECHO_LIMIT
        assert cut.endswith("...")

    def test_a_value_at_the_limit_is_whole(self):
        """The limit counts the repr, quotes and all."""
        text = "x" * (ECHO_LIMIT - 2)

        assert echo(text) == repr(text)

    def test_the_limit_counts_the_repr_not_the_value(self):
        """Nineteen line ends are 38 characters and 59 once spelled."""
        assert len(echo("a\n" * 19)) == ECHO_LIMIT

    def test_an_integer_python_will_not_spell_is_named_not_raised(self):
        """``repr(10**5000)`` raises ``ValueError``, and so did the report."""
        assert echo(10**5000) == "an int too long to spell"
        assert echo([10**5000]) == "a list too long to spell"
        assert echo({"a": 10**5000}) == "a dict too long to spell"

    def test_text_is_cut_without_being_quoted(self):
        """A key in a path is spelled bare."""
        assert shorten("turnpoints") == "turnpoints"
        assert len(shorten("k" * 1_000_000)) == ECHO_LIMIT


class TestAValidationErrorDoesNotGrowWithTheTask:
    """A task can break one rule at every turnpoint."""

    @staticmethod
    def _issues(count: int) -> list[ValidationIssue]:
        return [
            ValidationIssue(ValidationRule.NEGATIVE_RADIUS, f"issue {i}")
            for i in range(count)
        ]

    @pytest.mark.parametrize("count", [1, ISSUES_SHOWN])
    def test_a_few_issues_are_all_spelled_out(self, count):
        """As before: the message a caller matched is unchanged."""
        error = TaskValidationError(self._issues(count))

        assert str(error) == "; ".join(f"issue {i}" for i in range(count))

    def test_many_issues_are_counted_and_all_kept(self):
        """29 900 of them were 2.9 MB of message."""
        error = TaskValidationError(self._issues(29_900))

        assert str(error) == (
            "issue 0; issue 1; issue 2; issue 3; issue 4; and 29895 more"
        )
        assert len(error.issues) == 29_900


class TestAPathIsSpelledWithinABound:
    """A document nests a hundred deep, and each level adds a key to the path."""

    def test_a_short_path_is_whole(self):
        """As it always read."""
        error = MalformedPayloadError("expected a number", "turnpoints[2].radius")

        assert str(error) == "turnpoints[2].radius: expected a number"

    def test_a_path_at_the_limit_is_whole(self):
        """The limit counts the path alone."""
        path = "k" * PATH_LIMIT

        assert str(MalformedPayloadError("why", path)) == f"{path}: why"

    def test_a_long_path_keeps_its_end(self):
        """The end names the value; the attribute keeps all of it."""
        path = ".".join(f"level{i}" for i in range(100)) + ".radius"
        error = MalformedPayloadError("expected a number", path)

        assert error.path == path
        assert str(error).startswith("...")
        assert str(error).endswith(".radius: expected a number")
        assert len(str(error)) == PATH_LIMIT + len(": expected a number")

    def test_a_path_grown_from_inside_is_cut_too(self):
        """``inside`` builds the path a level at a time."""
        error = MalformedPayloadError("why", "leaf")
        for _ in range(100):
            error = error.inside("k" * ECHO_LIMIT)

        assert len(str(error)) == PATH_LIMIT + len(": why")
        assert str(error).endswith(".leaf: why")
