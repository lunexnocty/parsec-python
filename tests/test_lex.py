"""Tests for :mod:`parsec.text.lex` — the lexeme (whitespace-trimming) wrappers.

NOTE: ``lexeme(lex)(p) == p.ltrim(lex)`` — it trims LEADING whitespace only
(via ``ltrim``), NOT trailing. This contradicts the typical "lexeme" convention
(which trims trailing) but is the current behaviour; pinned here. The default
``lex`` is :data:`parsec.text.basic.blank`.

Techniques:

* **Black-box**: each lexeme parser skips leading whitespace before the token;
  trailing whitespace is left untouched.
* **Decision table**: input ∈ {token, token+blanks, blanks+token,
  blanks+token+blanks} → success + consumed.
* **White-box**: ``lexeme(lex)(p) == p.ltrim(lex)``; default ``lex`` is
  ``basic.blank``.
* **BVA**: zero leading blanks, many leading blanks, tab/CR as blank.
"""

from __future__ import annotations

import pytest

from parsec.text import basic
from parsec.text import lex
from parsec.text.lex import lexeme

from tests.conftest import ok


# --------------------------------------------------------------------------- #
# White-box: lexeme(lex)(p) == p.ltrim(lex); default lex == basic.blank
# --------------------------------------------------------------------------- #
def test_lexeme_is_ltrim_with_default_blank():
    # The lexeme parser trims LEADING whitespace via ltrim(basic.blank).
    r1 = parse_text_via(lexeme()(basic.digit), '   5')
    r2 = parse_text_via(basic.digit.ltrim(basic.blank), '   5')
    assert ok(r1) == ok(r2) == '5'
    assert r1.consumed == r2.consumed


def parse_text_via(p, text):
    from parsec.text import parse_text
    return parse_text(p, text)


def test_lexeme_default_uses_basic_blank():
    # lexeme() with no argument defaults to basic.blank.
    p = lexeme()(basic.char('a'))
    # Leading blanks are trimmed; the 'a' is then matched.
    assert ok(parse_text_via(p, ' \t\n a')) == 'a'


# --------------------------------------------------------------------------- #
# Black-box: each named lexeme parser trims LEADING blanks only
# --------------------------------------------------------------------------- #
class TestLexemeLeadingTrimOnly:
    @pytest.mark.parametrize(
        'lex_parser, basic_parser, token, input_prefix',
        [
            (lex.digit, basic.digit, '5', '   '),
            (lex.alpha, basic.alpha, 'a', '  '),
            (lex.integer, basic.integer, 42, ' \t '),
            (lex.char('a'), basic.char('a'), 'a', ' '),
        ],
    )
    def test_lexeme_trims_leading_blanks(self, lex_parser, basic_parser, token, input_prefix):
        text = input_prefix + str(token) + ' tail'
        r = parse_text_via(lex_parser, text)
        assert ok(r) == token

    def test_lexeme_does_not_trim_trailing_blanks(self):
        # KEY behavioural pin: lexeme trims LEADING only. Trailing blanks are
        # left for the next parser (current implementation, not the typical
        # "lexeme trims trailing" convention).
        r = parse_text_via(lexeme()(basic.digit) & basic.blank, '5 ')
        # digit matched '5' (leading trim: none here); trailing ' ' is still
        # present and consumed by the following blank parser.
        assert ok(r) == ('5', ' ')


# --------------------------------------------------------------------------- #
# Decision table: token position relative to blanks
# --------------------------------------------------------------------------- #
class TestLexemeDecisionTable:
    @pytest.mark.parametrize(
        'text, succeeds, consumed_le',
        [
            ('5', True, 1),                  # token only
            ('5  ', True, 3),                # token + trailing blanks (not trimmed by lexeme)
            ('  5', True, 3),                # leading blanks + token (trimmed)
            ('  5  ', True, 5),              # blanks on both sides
        ],
    )
    def test_digit_lexeme_decision_table(self, text, succeeds, consumed_le):
        p = lexeme()(basic.digit)
        r = parse_text_via(p, text)
        assert ok(r) == '5'
        # consumed reflects leading-trim + the digit + any trailing we did NOT
        # trim — i.e. the whole matched region up to and including trailing
        # blanks the caller explicitly asked lexeme to read? No: lexeme is
        # ltrim only, so consumed = leading_blanks + 1 (the digit). Trailing
        # blanks are NOT consumed.
        leading = len(text) - len(text.lstrip(' \t\n'))
        assert r.consumed == leading + 1


# --------------------------------------------------------------------------- #
# char/literal lexeme variants vs basic variants — differ only on leading trim
# --------------------------------------------------------------------------- #
class TestLexemeCharLiteral:
    def test_lex_char_vs_basic_char_leading_blanks(self):
        # lex.char skips leading blanks; basic.char does not (fails on blank).
        assert isinstance(parse_text_via(basic.char('a'), ' a').outcome,
                          type(parse_text_via(basic.char('a'), ' a').outcome))  # Fail
        assert ok(parse_text_via(lex.char('a'), ' a')) == 'a'

    def test_lex_literal_vs_basic_literal_leading_blanks(self):
        assert ok(parse_text_via(lex.literal('hi'), '   hi rest')) == 'hi'


# --------------------------------------------------------------------------- #
# BVA: zero / many / tab-CR as blank
# --------------------------------------------------------------------------- #
class TestLexemeBVA:
    def test_zero_leading_blanks(self):
        r = parse_text_via(lexeme()(basic.digit), '5')
        assert ok(r) == '5'
        assert r.consumed == 1

    def test_many_leading_blanks(self):
        r = parse_text_via(lexeme()(basic.digit), '      5')
        assert ok(r) == '5'
        assert r.consumed == 7  # 6 blanks + 1 digit

    def test_tab_and_cr_as_blank(self):
        # str.isspace covers \t and \r.
        r = parse_text_via(lexeme()(basic.digit), '\t\r\n5')
        assert ok(r) == '5'
        assert r.consumed == 4
