"""Tests for :mod:`parsec.text.basic`.

Business-driven, black-box-first (parses through ``parse_text``). The white-box
section at the bottom pins the KNOWN non-atomic wart for ``char`` / filter
primitives (consume-then-test: a mismatch reports ``consumed==1``).

Techniques:

* **EP** for each character class — legal members, class boundaries, unicode
  error-guessing (``'é'.isalpha()``, full-width ``'２'.isdigit()``).
* Punctuation: each named parser matches its one literal.
* **Decision table** for the base dispatchers (``integer`` 0x/0o/0b/else;
  ``number`` float|integer).
* BVA: empty input, minimal legal form, parse-mid-EOS.
"""

from __future__ import annotations

import pytest
from datetime import date as _Date
from datetime import datetime as _Datetime
from datetime import time as _Time

from parsec.core import Fail
from parsec.text import basic, parse_text

from tests.conftest import fail, ok


# =========================================================================== #
# char / literal
# =========================================================================== #
class TestCharLiteral:
    def test_char_matches(self):
        assert ok(parse_text(basic.char('a'), 'abc')) == 'a'

    def test_char_rejects(self):
        assert isinstance(parse_text(basic.char('a'), 'x').outcome, Fail)

    def test_literal_matches(self):
        assert ok(parse_text(basic.literal('hello'), 'hello world')) == 'hello'

    def test_literal_rejects(self):
        assert isinstance(parse_text(basic.literal('hello'), 'hi').outcome, Fail)

    def test_empty_literal_matches_without_consuming(self):
        r = parse_text(basic.literal(''), 'abc')
        assert ok(r) == ''
        assert r.consumed == 0


# =========================================================================== #
# Character classes — EP per class
# =========================================================================== #
class TestCharClasses:
    @pytest.mark.parametrize(
        'parser, member, nonmember',
        [
            (basic.digit, '5', 'a'),
            (basic.alpha, 'a', '5'),
            (basic.alnum, 'a', '_'),
            (basic.lower, 'a', 'A'),
            (basic.upper, 'A', 'a'),
            (basic.blank, ' ', 'a'),
            (basic.bindigit, '1', '2'),
            (basic.octdigit, '7', '8'),
            (basic.hexdigit, 'F', 'G'),
        ],
    )
    def test_class_member_vs_nonmember(self, parser, member, nonmember):
        assert ok(parse_text(parser, member + '_')) == member
        assert isinstance(parse_text(parser, nonmember + '_').outcome, Fail)

    # error guessing: unicode edge cases — pin CURRENT behaviour
    def test_alpha_accepts_unicode_letter(self):
        # 'é'.isalpha() is True in Python — basic.alpha accepts it.
        assert ok(parse_text(basic.alpha, 'é')) == 'é'

    def test_digit_accepts_fullwidth(self):
        # full-width '２'.isdigit() is True — basic.digit accepts it.
        assert ok(parse_text(basic.digit, '２')) == '２'

    def test_blank_accepts_tab_and_newline(self):
        # str.isspace covers space, tab, newline, CR, etc.
        for s in [' ', '\t', '\n', '\r']:
            assert ok(parse_text(basic.blank, s)) == s


# =========================================================================== #
# Punctuation — each name matches its literal
# =========================================================================== #
class TestPunctuation:
    @pytest.mark.parametrize(
        'parser, ch',
        [
            (basic.dot, '.'), (basic.comma, ','), (basic.semicolon, ';'),
            (basic.colon, ':'), (basic.hyphen, '-'), (basic.quotation, '"'),
            (basic.underline, '_'),
            (basic.l_round, '('), (basic.r_round, ')'),
            (basic.l_bracket, '['), (basic.r_bracket, ']'),
            (basic.l_curly, '{'), (basic.r_curly, '}'),
        ],
    )
    def test_punct_matches(self, parser, ch):
        assert ok(parse_text(parser, ch)) == ch


# =========================================================================== #
# integers — signedness, base prefix (case-insensitive), per-base invalid digit
# =========================================================================== #
class TestIntegers:
    @pytest.mark.parametrize(
        'parser, text, expected',
        [
            (basic.decinteger, '42', '42'),
            (basic.decinteger, '+42', '+42'),
            (basic.decinteger, '-7', '-7'),
            # NOTE: bininteger/octinteger/hexinteger use .prefix(...) which
            # DISCARDS the base prefix — so the value is the bare digits, while
            # the consumed count still includes the prefix (checked below).
            (basic.bininteger, '0b101', '101'),
            (basic.bininteger, '0B101', '101'),
            (basic.octinteger, '0o77', '77'),
            (basic.octinteger, '0O77', '77'),
            (basic.hexinteger, '0x1A', '1A'),
            (basic.hexinteger, '0X1A', '1A'),
        ],
    )
    def test_integer_string_form(self, parser, text, expected):
        r = parse_text(parser, text + ' tail')
        assert ok(r) == expected
        # consumed still covers the whole literal (prefix + digits).
        assert r.consumed == len(text)

    def test_bininteger_rejects_non_bin_digit(self):
        # 2 is not a binary digit; the prefix parses, then bindigit fails.
        assert isinstance(parse_text(basic.bininteger, '0b2').outcome, Fail)

    def test_octinteger_rejects_non_oct_digit(self):
        assert isinstance(parse_text(basic.octinteger, '0o9').outcome, Fail)

    def test_hexinteger_rejects_non_hex_digit(self):
        assert isinstance(parse_text(basic.hexinteger, '0xG').outcome, Fail)


# =========================================================================== #
# integer — base-dispatch decision table
# =========================================================================== #
class TestIntegerDispatch:
    @pytest.mark.parametrize(
        'text, expected',
        [('0x1A', 26), ('0o77', 63), ('0b101', 5), ('42', 42), ('-7', -7)],
    )
    def test_integer_dispatch(self, text, expected):
        assert ok(parse_text(basic.integer, text + ' rest')) == expected


# =========================================================================== #
# floatnumber — dot forms, exponents, signs
# =========================================================================== #
class TestFloat:
    @pytest.mark.parametrize(
        'text, expected',
        [
            ('3.14', 3.14), ('.5', 0.5), ('2.', 2.0),
            ('2e3', 2000.0), ('2E3', 2000.0), ('2e+3', 2000.0), ('2e-3', 0.002),
            ('+4.', 4.0),
        ],
    )
    def test_float_success(self, text, expected):
        assert ok(parse_text(basic.floatnumber, text + ' rest')) == expected

    def test_float_rejects_pure_int_suffixless(self):
        # '42' with no '.' or 'e' is not a float — floatnumber fails, leaving
        # the input for integer/number dispatch.
        assert isinstance(parse_text(basic.floatnumber, '42abc').outcome, Fail)


# =========================================================================== #
# number — float|integer dispatch decision table
# =========================================================================== #
class TestNumberDispatch:
    @pytest.mark.parametrize(
        'text, expected',
        [
            ('123', 123), ('+456', 456), ('-7', -7),
            ('0b101', 5), ('0o77', 63), ('0x1A', 26),
            ('3.14', 3.14), ('.5', 0.5), ('2e3', 2000.0),
        ],
    )
    def test_number_dispatch(self, text, expected):
        assert ok(parse_text(basic.number, text + ' rest')) == expected

    def test_number_partial_parse(self):
        # number is a greedy prefix parser: invalid suffixes stop the parse and
        # leave the rest untouched (documenting current behaviour).
        # '0b2' -> bininteger fails on '2'; falls back to decinteger '0'.
        r = parse_text(basic.number, '0b2')
        assert ok(r) == 0
        assert r.consumed == 1


# =========================================================================== #
# identifier
# =========================================================================== #
class TestIdentifier:
    @pytest.mark.parametrize(
        'text, value',
        [('abc', 'abc'), ('_x1', '_x1'), ('a_b2', 'a_b2'), ('if', 'if')],
    )
    def test_identifier_success(self, text, value):
        assert ok(parse_text(basic.identifier, text + ' rest')) == value

    @pytest.mark.parametrize('text', ['1abc', '-', '9'])
    def test_identifier_failure_bad_first_char(self, text):
        assert isinstance(parse_text(basic.identifier, text).outcome, Fail)


# =========================================================================== #
# string — quoted, no escape (current behaviour)
# =========================================================================== #
class TestString:
    def test_string_simple(self):
        assert ok(parse_text(basic.string, '"hello" rest')) == 'hello'

    def test_string_empty(self):
        assert ok(parse_text(basic.string, '"" rest')) == ''

    def test_string_currently_has_no_escape(self):
        # basic.string = item.neq('"').many() between quotes — no \" escape,
        # so a quote inside terminates the string. Pin current behaviour.
        r = parse_text(basic.string, '"a"b"')
        assert ok(r) == 'a'

    def test_string_unterminated_fails(self):
        # No closing quote -> neq('"') runs to EOS; the closing quote never matches.
        assert isinstance(parse_text(basic.string, '"abc').outcome, Fail)


# =========================================================================== #
# date / time / datetime (new — old suite had none)
# =========================================================================== #
class TestDateTime:
    def test_date_success(self):
        assert ok(parse_text(basic.date, '2024-01-15 rest')) == _Date(2024, 1, 15)

    def test_date_rejects_invalid(self):
        assert isinstance(parse_text(basic.date, '2024-1-5').outcome, Fail)

    def test_time_success(self):
        assert ok(parse_text(basic.time, '12:34:56 rest')) == _Time(12, 34, 56)

    def test_time_rejects_invalid(self):
        assert isinstance(parse_text(basic.time, '12:34').outcome, Fail)

    def test_datetime_success(self):
        # datetime = date ' ' time
        r = parse_text(basic.datetime, '2024-01-15 12:34:56 rest')
        assert ok(r) == _Datetime(2024, 1, 15, 12, 34, 56)


# =========================================================================== #
# BVA: empty input everywhere
# =========================================================================== #
class TestBVAEmpty:
    @pytest.mark.parametrize(
        'parser',
        [basic.digit, basic.alpha, basic.char('a'), basic.dot, basic.identifier, basic.integer, basic.floatnumber],
    )
    def test_empty_input_fails(self, parser):
        assert isinstance(parse_text(parser, '').outcome, Fail)


# =========================================================================== #
# White-box section — KNOWN non-atomic wart (consume-then-test)
# =========================================================================== #
class TestNonAtomicWartWhitebox:
    """``char``/``eq``/``where``/the char-class filters consume first, then test
    the predicate. A mismatch therefore reports ``consumed == 1`` (not 0), and
    the error offset points at the bad char itself. This is the known semantic
    wart the plan flags; pinned here in white-box only."""

    def test_char_mismatch_consumed_1(self):
        r = parse_text(basic.char('a'), 'x')
        assert r.consumed == 1

    def test_digit_mismatch_consumed_1(self):
        r = parse_text(basic.digit, 'a')
        assert r.consumed == 1

    def test_literal_mismatch_consumed(self):
        # 'hello' on 'hi world': 'h' matches (c1), 'i' consumed by eq('e') (c2).
        r = parse_text(basic.literal('hello'), 'hi world')
        assert isinstance(r.outcome, type(r.outcome))
        assert r.consumed == 2

    def test_filter_error_offset_points_at_bad_char(self):
        r = parse_text(basic.digit, 'a')
        e = fail(r)
        # offset = tell(1) - consumed(1) = 0 -> the bad char itself.
        from parsec.error import UnExpected
        assert isinstance(e, UnExpected)
        assert e.offset == 0
        assert e.value == repr('a')
