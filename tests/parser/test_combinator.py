"""Correctness tests for the iterative repetition / chaining combinators.

These pin down the semantics that are easy to get wrong when moving from
recursion to iteration: left/right associativity, the trailing-operator rule
for ``chainl1`` (a trailing operator must be left for an outer parser), and
``many`` stopping at a boundary without swallowing the first non-matching token.
"""

from parsec import item
from parsec.core import Okay
from parsec.text import basic, parse_text
from parsec.utils import curry


def _ok(result):
    """Assert a successful result and return its value (also narrows for pyright)."""
    outcome = result.outcome
    assert isinstance(outcome, Okay)
    return outcome.value


@curry
def _add(x, y):
    return x + y


@curry
def _sub(x, y):
    return x - y


@curry
def _pow(x, y):
    return x ** y


_digit_int = basic.digit.map(int)
_addsub = (item.eq('+') @ (lambda _: _add)) | (item.eq('-') @ (lambda _: _sub))
_powop = item.eq('^') @ (lambda _: _pow)

_chainl = _digit_int.chainl1(_addsub)
_chainr = _digit_int.chainr1(_powop)


class TestChainl1:
    def test_left_associative(self):
        # (8 - 3) - 2 == 3, not 8 - (3 - 2) == 7
        result = parse_text(_chainl, '8-3-2')
        assert _ok(result) == 3
        assert result.consumed == 5

    def test_trailing_operator_is_left_behind(self):
        # "1+2+" must yield 3 having consumed only "1+2"; the trailing "+"
        # stays available for whatever comes after.
        result = parse_text(_chainl, '1+2+')
        assert _ok(result) == 3
        assert result.consumed == 3

    def test_single_operand(self):
        result = parse_text(_chainl, '5')
        assert _ok(result) == 5
        assert result.consumed == 1

    def test_long_chain_no_recursion(self):
        n = 2000
        result = parse_text(_chainl, '+'.join(['1'] * n))
        assert _ok(result) == n
        assert result.consumed == 2 * n - 1


class TestChainr1:
    def test_right_associative(self):
        # 2 ^ (3 ^ 2) == 512, not (2 ^ 3) ^ 2 == 64
        result = parse_text(_chainr, '2^3^2')
        assert _ok(result) == 512
        assert result.consumed == 5

    def test_single_operand(self):
        result = parse_text(_chainr, '7')
        assert _ok(result) == 7
        assert result.consumed == 1

    def test_long_chain_no_recursion(self):
        n = 2000
        # 1^1^...^1 == 1 regardless of associativity.
        result = parse_text(_chainr, '^'.join(['1'] * n))
        assert _ok(result) == 1
        assert result.consumed == 2 * n - 1


class TestManyBoundary:
    def test_stops_without_consuming_first_non_match(self):
        # `digit.many()` on "123abc": the failing attempt on 'a' is rewound,
        # so 'a' is NOT consumed.
        result = parse_text(basic.digit.many(), '123abc')
        assert _ok(result) == ['1', '2', '3']
        assert result.consumed == 3

    def test_empty(self):
        result = parse_text(basic.digit.many(), 'abc')
        assert _ok(result) == []
        assert result.consumed == 0

    def test_some_requires_one(self):
        from parsec.core import Fail

        result = parse_text(basic.digit.some(), 'abc')
        assert isinstance(result.outcome, Fail)
