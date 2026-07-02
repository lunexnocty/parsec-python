"""Tests for :mod:`parsec.combinator`.

Per the de-duplication rule, this module ONLY verifies that each ``combinator.*``
function delegates to the corresponding ``Parser`` method (curried arg order
and all). The *semantics* of each combinator are tested once in
:mod:`tests.test_core` — not repeated here.

Techniques:

* **Black-box delegation equivalence** (parametrized over every
  ``combinator.*`` name): ``combinator.f(args, p)`` behaves identically to
  ``p.method(args)``.
* **sel / seq variadic BVA**: 2-arg (minimum), 9-arg (last overload position),
  10+ arg (varargs path); sel reduces via ``|``, seq via ``&``.
"""

from __future__ import annotations

from typing import Any, cast

import pytest

from parsec import combinator, item
from parsec.core import Okay, Parser
from parsec.text import basic, parse_text
from parsec.utils import curry

from tests.conftest import ok


def _digit_int():
    return basic.digit.map(int)


# --------------------------------------------------------------------------- #
# Black-box delegation: curried wrappers reverse-apply to a parser, producing
# behaviour identical to the direct method call.
# --------------------------------------------------------------------------- #
# (combinator_name, args_to_pass_before_parser, sample_input, sample_parser,
#  expected_outcome_kind, expected_value)
DELEGATION_CASES = [
    # 1-arg wrappers taking just (p)
    ('some', (), basic.digit, '12a', 'ok', ['1', '2']),
    ('many', (), basic.digit, '12a', 'ok', ['1', '2']),
    ('maybe', (), basic.digit, 'a', 'ok', None),
    # curried(fn, p) wrappers — (extra_arg, ...) before p
    ('bind', (lambda d: Parser.okay(d + '!'),), basic.digit, '5', 'ok', '5!'),
    ('fmap', (str.upper,), basic.digit, '5', 'ok', '5'),
    ('apply', (Parser.okay(lambda x: x + x),), basic.digit.map(int), '3', 'ok', 6),
    ('default', ('X',), basic.digit, 'a', 'ok', 'X'),
    ('prefix', (basic.alpha,), basic.digit, 'a5', 'ok', '5'),
    ('suffix', (basic.alpha,), basic.digit, '5a', 'ok', '5'),
    ('between', (basic.alpha, basic.dot), basic.digit, 'a5.', 'ok', '5'),
    ('ltrim', (basic.blank,), basic.digit, '  5', 'ok', '5'),
    ('rtrim', (basic.blank,), basic.digit, '5  ', 'ok', '5'),
    ('trim', (basic.blank,), basic.digit, ' 5 ', 'ok', '5'),
    ('sep_by', (basic.comma,), basic.digit, '1,2', 'ok', ['1', '2']),
    ('end_by', (basic.comma,), basic.digit, '1,2,', 'ok', ['1', '2']),
    ('many_till', (basic.alpha,), basic.digit, '12a', 'ok', ['1', '2']),
    ('repeat', (2,), basic.digit, '12', 'ok', ['1', '2']),
    ('where', (lambda c: c == 'a',), item, 'a', 'ok', 'a'),
    ('eq', ('a',), item, 'a', 'ok', 'a'),
    ('neq', ('a',), item, 'b', 'ok', 'b'),
    ('range', ('01',), item, '1', 'ok', '1'),
    ('chainl1', (item.eq('+').map(lambda _: curry(lambda x, y: x + y)),), _digit_int(), '1+2', 'ok', 3),
    ('chainr1', (item.eq('^').map(lambda _: curry(lambda x, y: x ** y)),), _digit_int(), '2^3', 'ok', 8),
    ('chainl', (item.eq('+').map(lambda _: curry(lambda x, y: x + y)), 0), _digit_int(), '1+2', 'ok', 3),
    ('chainr', (item.eq('^').map(lambda _: curry(lambda x, y: x ** y)), 1), _digit_int(), '2^3', 'ok', 8),
    ('label', ('thing',), basic.digit, 'a', 'fail', None),
    ('as_type', (object,), basic.digit, '5', 'ok', '5'),
]


@pytest.mark.parametrize('name, args, p, text, kind, expected', DELEGATION_CASES)
def test_curried_wrapper_delegates_to_method(name, args, p, text, kind, expected):
    """combinator.<name>(*args, p) must behave like p.<method>(*args)."""
    f = getattr(combinator, name)
    # Find the method by matching the (non-private) method names combinator wraps.
    method_name = {
        'bind': 'bind', 'fmap': 'map', 'apply': 'apply',
        'some': 'some', 'many': 'many', 'maybe': 'maybe', 'default': 'default',
        'prefix': 'prefix', 'suffix': 'suffix', 'between': 'between',
        'ltrim': 'ltrim', 'rtrim': 'rtrim', 'trim': 'trim',
        'sep_by': 'sep_by', 'end_by': 'end_by', 'many_till': 'many_till',
        'repeat': 'repeat', 'where': 'where', 'eq': 'eq', 'neq': 'neq',
        'range': 'range',
        'chainl1': 'chainl1', 'chainr1': 'chainr1',
        'chainl': 'chainl', 'chainr': 'chainr',
        'label': 'label', 'as_type': 'as_type',
    }[name]
    method = getattr(p, method_name)

    via_wrapper = parse_text(f(*args, p), text)
    via_method = parse_text(method(*args), text)
    # Identical outcome kind, value, and consumed.
    assert type(via_wrapper.outcome) is type(via_method.outcome)
    assert via_wrapper.consumed == via_method.consumed
    if isinstance(via_wrapper.outcome, Okay):
        assert via_wrapper.outcome.value == via_method.outcome.value  # type: ignore[union-attr]  # narrowed by isinstance above
    # And the via-wrapper result matches the explicit expectation.
    if kind == 'ok':
        assert ok(via_wrapper) == expected
    else:
        assert isinstance(via_wrapper.outcome, type(via_method.outcome))


# --------------------------------------------------------------------------- #
# Non-curried wrappers: alter / pair / otherwise delegate directly.
# --------------------------------------------------------------------------- #
def test_alter_pair_otherwise_delegate():
    a = combinator.alter(basic.digit, basic.alpha)
    b = basic.digit.alter(basic.alpha)
    assert ok(parse_text(a, 'a')) == ok(parse_text(b, 'a'))

    p1 = combinator.pair(basic.digit, basic.alpha)
    p2 = basic.digit.pair(basic.alpha)
    assert ok(parse_text(p1, '1a')) == ok(parse_text(p2, '1a')) == ('1', 'a')

    o1 = combinator.otherwise(basic.digit, basic.alpha)
    o2 = basic.digit.otherwise(basic.alpha)
    assert ok(parse_text(o1, 'a')) == ok(parse_text(o2, 'a')) == 'a'


# --------------------------------------------------------------------------- #
# sel / seq variadic: BVA at the 2/9/10+ boundaries
# --------------------------------------------------------------------------- #
class TestSelSeqVariadic:
    def test_sel_minimum_two(self):
        # sel requires at least 2 parsers; reduces via |.
        p = combinator.sel(basic.digit, basic.alpha)
        assert ok(parse_text(p, 'a')) == 'a'

    def test_sel_nine_args_last_overload_position(self):
        # 9 args is the largest explicit overload; still works.
        parsers = [basic.digit] + [basic.alpha] * 8
        p = combinator.sel(*parsers)
        assert ok(parse_text(p, 'a')) == 'a'

    def test_sel_ten_plus_uses_varargs(self):
        # 10+ args falls through to the *_ps varargs path.
        parsers = [basic.digit] + [basic.alpha] * 11
        p = combinator.sel(*parsers)
        assert ok(parse_text(p, 'a')) == 'a'

    def test_seq_minimum_two(self):
        p = combinator.seq(basic.digit, basic.alpha)
        assert ok(parse_text(p, '1a')) == ('1', 'a')

    def test_seq_nine_args(self):
        # 9 distinct parsers sequenced; & flattens to a 9-tuple.
        p = combinator.seq(item, item, item, item, item, item, item, item, item)
        r = parse_text(cast(Any, p), '123456789')  # cast: seq keeps item's generic I
        assert ok(r) == tuple('123456789')

    def test_seq_ten_plus_uses_varargs(self):
        p = combinator.seq(*[item] * 11)
        r = parse_text(p, 'abcdefghijk')
        assert ok(r) == tuple('abcdefghijk')

    # white-box: sel reduces with | (so order matters — first wins)
    def test_sel_first_wins(self):
        p = combinator.sel(basic.digit, basic.alpha)
        # On '1' digit (first) wins, not alpha.
        assert ok(parse_text(p, '1')) == '1'

    # white-box: seq reduces with & (tuple flattening)
    def test_seq_flattens_via_ampersand(self):
        # seq of 3 produces a flat 3-tuple, not nested pairs.
        p = combinator.seq(basic.digit, basic.alpha, basic.digit)
        assert ok(parse_text(p, '1a2')) == ('1', 'a', '2')
