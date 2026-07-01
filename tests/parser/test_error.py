"""Phase 4: errors carry offset + user_state snapshot; positions render lazily.

Leaf errors capture the stream offset and a user-state snapshot at the failure
point. ``line:col`` is resolved at render time via a ``pos_fn`` threaded down
the error tree from the root (the parse entry points attach
``stream.line_col``). ``__eq__``/``__hash__`` compare ``value``+``offset`` only
and deliberately ignore the ``user_state`` snapshot so ``Expected.resolve()``
dedup still works.
"""

import pytest

from parsec.core import Fail
from parsec.error import AlterError, EOSError, Expected, UnExpected
from parsec.text import basic, parse, parse_text


# --- line:col + user_state rendering on a raised UnExpected -----------------


def test_unexpected_renders_line_col_and_user_state():
    # basic.digit = item.where(str.isdigit): item reads 'a' (offset 0->1),
    # where's predicate fails -> UnExpected("'a'", offset=0, TextState()).
    # The offset points at the bad char itself (tell - consumed), not past it.
    with pytest.raises(UnExpected) as ei:
        parse(basic.digit, 'ab\ncd')
    e = ei.value
    assert e.value == repr('a')
    assert e.offset == 0
    assert e.user_state is not None  # the TextState snapshot
    # pos_fn was attached by parse(); line_col(0) of 'ab\ncd' is (1, 1).
    s = str(e)
    assert '1:1' in s
    assert 'state=' in s  # user_state rendered


def test_unexpected_renders_line_two():
    # Reach line 2: consume 'ab\n' then fail on 'c' (not a digit). The bad char
    # 'c' is at offset 3 -> line_col(3) of 'ab\ncd' is (2, 1).
    # (`>>` is bind, so the continuation is a function returning the next parser.)
    p = basic.literal('ab\n') >> (lambda _: basic.digit)
    with pytest.raises(UnExpected) as ei:
        parse(p, 'ab\ncd')
    e = ei.value
    assert e.offset == 3
    assert '2:1' in str(e)


def test_unexpected_without_pos_fn_falls_back_to_offset():
    # A bare UnExpected (no pos_fn) renders 'offset N'.
    e = UnExpected("'x'", 7, None)
    assert 'offset 7' in str(e)
    assert 'state=' not in str(e)  # user_state is None -> omitted


# --- error tree (Expected/AlterError) rendering with positions --------------


def test_expected_tree_renders_child_positions():
    # Both alternatives fail on '_' (neither digit nor alpha): alter joins the
    # two errors (each failing at offset 0, the bad char), then label wraps the
    # joined error in an Expected. line_col(0) of '_' is (1, 1).
    p = (basic.digit | basic.alpha).label('alphanum')
    r = parse_text(p, '_')
    assert isinstance(r.outcome, Fail)
    e = r.outcome.error
    assert isinstance(e, Expected)
    out = e.pretty()
    # The root Expected line + at least one positioned child.
    assert 'Expected alphanum' in out
    assert '1:1' in out


def test_altererror_renders():
    p = basic.digit | basic.alpha
    r = parse_text(p, '_')
    # label-less: the top error is the joined AlterError.
    assert isinstance(r.outcome, Fail)
    e = r.outcome.error
    assert isinstance(e, AlterError)
    assert 'AlterError' in str(e)


# --- __eq__/__hash__ ignore user_state so dedup still works -----------------


def test_unexpected_equal_ignores_user_state():
    a = UnExpected("'x'", 5, 'state-A')
    b = UnExpected("'x'", 5, 'state-B')
    assert a == b
    assert hash(a) == hash(b)
    # Different value or offset breaks equality.
    assert a != UnExpected("'y'", 5, 'state-A')
    assert a != UnExpected("'x'", 6, 'state-A')


def test_expected_resolve_dedups_equal_leaf_errors():
    # Two leaves equal in value+offset but differing in user_state collapse to
    # one child after resolve() (it builds a set, keyed on value+offset).
    leaf_a = UnExpected("'x'", 3, 'state-A')
    leaf_b = UnExpected("'x'", 3, 'state-B')
    exp = Expected('thing', [leaf_a, leaf_b])
    assert len(exp.children) == 1


def test_expected_and_altererror_equality():
    c1 = UnExpected("'a'", 0, None)
    c2 = UnExpected("'b'", 1, None)
    assert Expected('x', [c1, c2]) == Expected('x', [c1, c2])
    assert Expected('x', [c1, c2]) != Expected('y', [c1, c2])
    assert AlterError([c1, c2]) == AlterError([c1, c2])
    assert AlterError([c1, c2]) != AlterError([c1])


# --- EOSError is a function returning an UnExpected('<EOS>', ...) -----------


def test_eoserror_is_unexpected_eos():
    e = EOSError(9, None)
    assert isinstance(e, UnExpected)
    assert e.value == '<EOS>'
    assert e.offset == 9
    assert 'EOS' in str(e)


def test_eoserror_on_end_of_input():
    # item at EOS produces an EOSError (an UnExpected('<EOS>', ...)).
    # basic.digit = item.where(...): item hits EOS first and fails.
    with pytest.raises(UnExpected) as ei:
        parse(basic.digit, '')
    e = ei.value
    assert e.value == '<EOS>'
    assert e.offset == 0
    assert '1:1' in str(e)  # line_col(0) is (1, 1)
