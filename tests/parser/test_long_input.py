"""Long-input regression tests for the repetition / chaining combinators.

These started life as a red-light baseline (they raised ``RecursionError``
because the combinators recursed once per matched element). Since Phase 1 made
them iterative, they pass and now also validate result correctness on large
inputs — kept as permanent regression so the recursion cannot silently return.
"""

from parsec import item, tokens
from parsec.core import Okay
from parsec.text import basic, parse_text

# Comfortably above CPython's default recursion limit (1000).
N = 3000


def test_many_long_digit_run():
    result = parse_text(basic.digit.many(), '1' * N)
    assert isinstance(result.outcome, Okay)
    assert result.outcome.value == ['1'] * N
    assert result.consumed == N


def test_blanks_long_run():
    result = parse_text(basic.blanks, ' ' * N)
    assert isinstance(result.outcome, Okay)
    assert result.outcome.value == ' ' * N
    assert result.consumed == N


def test_identifier_long_run():
    result = parse_text(basic.identifier, 'a' * N)
    assert isinstance(result.outcome, Okay)
    assert result.outcome.value == 'a' * N
    assert result.consumed == N


def test_number_long_run():
    result = parse_text(basic.number, '1' * N)
    assert isinstance(result.outcome, Okay)
    assert result.outcome.value == int('1' * N)
    assert result.consumed == N


def test_repeat_build_and_run():
    # Construction must not recurse, and running it must consume exactly n.
    result = parse_text(item.repeat(N), '1' * N)
    assert isinstance(result.outcome, Okay)
    assert result.outcome.value == ['1'] * N
    assert result.consumed == N


def test_tokens_long_literal():
    result = parse_text(tokens('a' * N), 'a' * N)
    assert isinstance(result.outcome, Okay)
    assert result.outcome.value == ['a'] * N
    assert result.consumed == N
