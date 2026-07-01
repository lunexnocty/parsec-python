"""Regression tests for the raw text parsers in :mod:`parsec.text.basic`.

These tests lock in the **current** behaviour so later refactor phases cannot
silently change it. They all go through the high-level ``parse_text`` entry
point (which centralizes ``Context`` construction), never building a
``Context`` directly.

Note on ``consumed`` for failing parses: single-token filter parsers
(``item.where`` / ``char`` / ``eq``) are currently *non-atomic* — they consume
the token first and only then test the predicate, so a mismatch still reports
``consumed == 1``. This is a known semantic wart (it affects when ``/``
commits) and is flagged for a later phase; the assertions below record the
behaviour as it stands today.
"""

import pytest

from parsec.core import Fail, Okay
from parsec.text import basic, parse, parse_text


# --------------------------------------------------------------------------- #
# literal
# --------------------------------------------------------------------------- #
class TestLiteral:
    def test_literal_success(self):
        result = parse_text(basic.literal('hello'), 'hello world')
        assert isinstance(result.outcome, Okay)
        assert result.outcome.value == 'hello'
        assert result.consumed == len('hello')

    def test_literal_failure_non_atomic(self):
        # ``item.eq('e')`` consumes 'i' before detecting the mismatch, so the
        # whole literal reports consumed == 2 ('h' matched + 'i' consumed on
        # the failing eq). Atomic single-token primitives would report 1.
        result = parse_text(basic.literal('hello'), 'hi world')
        assert isinstance(result.outcome, Fail)
        assert result.consumed == 2


# --------------------------------------------------------------------------- #
# number / integer / float
# --------------------------------------------------------------------------- #
class TestNumber:
    @pytest.mark.parametrize(
        'text, expected, consumed',
        [
            ('123', 123, 3),
            ('+456', 456, 4),
            ('-7', -7, 2),
            ('0b101', 5, 5),
            ('0o77', 63, 4),
            ('0x1A', 26, 4),
            ('3.14', 3.14, 4),
            ('.5', 0.5, 2),
            ('2e3', 2000.0, 3),
        ],
    )
    def test_number_success(self, text, expected, consumed):
        result = parse_text(basic.number, text + ' rest')
        assert isinstance(result.outcome, Okay)
        assert result.outcome.value == expected
        assert result.consumed == consumed

    @pytest.mark.parametrize('text', ['abc', '.'])
    def test_number_failure(self, text):
        result = parse_text(basic.number, text)
        assert isinstance(result.outcome, Fail)
        assert result.consumed == 1

    @pytest.mark.parametrize(
        # number is a greedy prefix parser: invalid suffixes simply stop the
        # parse and leave the rest untouched (documenting current behaviour).
        'text, value, consumed',
        [('0b2', 0, 1), ('0xG', 0, 1), ('2..3', 2.0, 2)],
    )
    def test_number_partial_parse(self, text, value, consumed):
        result = parse_text(basic.number, text)
        assert isinstance(result.outcome, Okay)
        assert result.outcome.value == value
        assert result.consumed == consumed


class TestInteger:
    @pytest.mark.parametrize(
        'text, expected, consumed',
        [('0x1A', 26, 4), ('0o77', 63, 4), ('0b101', 5, 5), ('42', 42, 2), ('-7', -7, 2)],
    )
    def test_integer_success(self, text, expected, consumed):
        result = parse_text(basic.integer, text + ' rest')
        assert isinstance(result.outcome, Okay)
        assert result.outcome.value == expected
        assert result.consumed == consumed


class TestFloat:
    @pytest.mark.parametrize(
        'text, expected, consumed',
        [('3.14', 3.14, 4), ('.5', 0.5, 2), ('2e3', 2000.0, 3), ('+4.', 4.0, 3)],
    )
    def test_float_success(self, text, expected, consumed):
        result = parse_text(basic.floatnumber, text + ' rest')
        assert isinstance(result.outcome, Okay)
        assert result.outcome.value == expected
        assert result.consumed == consumed


# --------------------------------------------------------------------------- #
# identifier
# --------------------------------------------------------------------------- #
class TestIdentifier:
    @pytest.mark.parametrize(
        'text, value, consumed', [('abc', 'abc', 3), ('_x1', '_x1', 3), ('a_b2', 'a_b2', 4)]
    )
    def test_identifier_success(self, text, value, consumed):
        result = parse_text(basic.identifier, text + ' rest')
        assert isinstance(result.outcome, Okay)
        assert result.outcome.value == value
        assert result.consumed == consumed

    @pytest.mark.parametrize('text', ['1abc', '-'])
    def test_identifier_failure(self, text):
        result = parse_text(basic.identifier, text)
        assert isinstance(result.outcome, Fail)
        assert result.consumed == 1


# --------------------------------------------------------------------------- #
# blanks
# --------------------------------------------------------------------------- #
class TestBlanks:
    def test_blanks_success(self):
        result = parse_text(basic.blanks, '   abc')
        assert isinstance(result.outcome, Okay)
        assert result.outcome.value == '   '
        assert result.consumed == 3

    def test_blanks_empty(self):
        result = parse_text(basic.blanks, 'abc')
        assert isinstance(result.outcome, Okay)
        assert result.outcome.value == ''
        assert result.consumed == 0


# --------------------------------------------------------------------------- #
# alpha / alnum (single-token character classes)
# --------------------------------------------------------------------------- #
class TestAlpha:
    @pytest.mark.parametrize('text', ['a', 'Z'])
    def test_alpha_success(self, text):
        result = parse_text(basic.alpha, text + '1')
        assert isinstance(result.outcome, Okay)
        assert result.outcome.value == text
        assert result.consumed == 1

    @pytest.mark.parametrize('text', ['1', '_', ' '])
    def test_alpha_failure(self, text):
        result = parse_text(basic.alpha, text)
        assert isinstance(result.outcome, Fail)
        assert result.consumed == 1


class TestAlnum:
    @pytest.mark.parametrize('text', ['a', '9'])
    def test_alnum_success(self, text):
        result = parse_text(basic.alnum, text + '_')
        assert isinstance(result.outcome, Okay)
        assert result.outcome.value == text
        assert result.consumed == 1

    @pytest.mark.parametrize('text', ['_', ' '])
    def test_alnum_failure(self, text):
        result = parse_text(basic.alnum, text)
        assert isinstance(result.outcome, Fail)
        assert result.consumed == 1


# --------------------------------------------------------------------------- #
# high-level parse() entry: value / raise contract
# --------------------------------------------------------------------------- #
class TestParseEntry:
    def test_parse_returns_value(self):
        assert parse(basic.integer, '42 rest') == 42

    def test_parse_raises_on_failure(self):
        with pytest.raises(Exception):
            parse(basic.integer, 'abc')
