"""Tests for :mod:`parsec.error`.

Techniques:

* **Black-box rendering** — ``UnExpected`` renders as
  ``UnExpected <value> at <line:col> {state=...}``; falls back to ``offset N``
  when no ``pos_fn`` is attached; omits the state segment when
  ``user_state is None``.
* **White-box contracts** — ``__hash__``/``__eq__`` ignore ``user_state``
  (so ``Expected.resolve()`` dedup works); ``Expected.resolve()`` flattens
  nested ``AlterError`` children and set-dedups; ``AlterError.join()`` flattens.
* **BVA** — empty children, single child, many children, deeply nested
  ``Expected(AlterError(Expected(...)))``.
* **EOSError** is a factory returning ``UnExpected('<EOS>', offset, state)``.
* **Hardened** — structured assertions (child counts, exact offsets, exact
  types) replace the old substring-matching weak assertions.
"""

from __future__ import annotations


from parsec.error import AlterError, EOSError, Expected, ParseErr, UnExpected


# --------------------------------------------------------------------------- #
# Black-box rendering: UnExpected
# --------------------------------------------------------------------------- #
def test_unexpected_renders_value_and_line_col():
    # pos_fn resolves offset -> (line, col); user_state renders as {state=...}.
    # pretty()/str() prepend a '\n' (the indent==0 pad), so we strip it.
    e = UnExpected("'x'", 0, 'ST')
    e.pos_fn = lambda off: (1, 1)
    s = str(e).lstrip('\n')
    assert s == "UnExpected 'x' at 1:1 {state='ST'}"


def test_unexpected_falls_back_to_offset_when_no_pos_fn():
    e = UnExpected("'x'", 7, None)
    # No pos_fn attached at all.
    assert 'offset 7' in str(e)
    # user_state is None -> the state segment is omitted.
    assert 'state=' not in str(e)


def test_unexpected_user_state_none_omits_state_segment():
    e = UnExpected("'y'", 3, None)
    e.pos_fn = lambda off: (2, 4)
    assert str(e).lstrip('\n') == "UnExpected 'y' at 2:4"


# --------------------------------------------------------------------------- #
# White-box: __hash__/__eq__ ignore user_state (dedup invariant)
# --------------------------------------------------------------------------- #
def test_unexpected_equal_ignores_user_state():
    a = UnExpected("'x'", 5, 'state-A')
    b = UnExpected("'x'", 5, 'state-B')
    assert a == b
    assert hash(a) == hash(b)


def test_unexpected_inequality_on_value_or_offset():
    base = UnExpected("'x'", 5, None)
    assert base != UnExpected("'y'", 5, None)
    assert base != UnExpected("'x'", 6, None)


# --------------------------------------------------------------------------- #
# BVA: Expected.resolve over child-list shapes
# --------------------------------------------------------------------------- #
def test_expected_resolve_empty_children():
    e = Expected('thing', [])
    assert e.children == []


def test_expected_resolve_single_child():
    leaf = UnExpected("'a'", 0, None)
    e = Expected('thing', [leaf])
    assert e.children == [leaf]


def test_expected_resolve_dedups_equal_leaves():
    # Two leaves equal in value+offset but differing in user_state collapse.
    leaf_a = UnExpected("'x'", 3, 'state-A')
    leaf_b = UnExpected("'x'", 3, 'state-B')
    e = Expected('thing', [leaf_a, leaf_b])
    assert len(e.children) == 1


def test_expected_resolve_flattens_nested_altererror_and_dedups():
    # Expected.resolve() flattens any AlterError child into its grandchildren
    # (one level of flattening) and dedups the result.
    a = UnExpected("'a'", 0, None)
    b = UnExpected("'b'", 1, None)
    a_dup = UnExpected("'a'", 0, 'other-state')  # equal to `a` after dedup
    nested = AlterError([a, b])
    e = Expected('thing', [nested, a_dup])
    # After flatten: children come from {a, b, a_dup}; dedup collapses a/a_dup.
    assert len(e.children) == 2
    assert a in e.children
    assert b in e.children


def test_expected_resolve_deeply_nested_via_join():
    # Two levels of AlterError nesting: join() flattens one level at a time.
    # When wrapped in Expected, resolve() flattens only direct AlterError
    # children — so we exercise AlterError.join() explicitly here.
    a = UnExpected("'a'", 0, None)
    b = UnExpected("'b'", 1, None)
    c = UnExpected("'c'", 2, None)
    inner = AlterError([b, c])
    outer = AlterError([a, inner])
    joined = outer.join()
    # join() flattens one level of AlterError children recursively here:
    # outer's children are [a, inner]; inner is AlterError -> flattened.
    flat = list(joined.children)
    assert a in flat
    assert b in flat
    assert c in flat


# --------------------------------------------------------------------------- #
# White-box: Expected / AlterError equality
# --------------------------------------------------------------------------- #
def test_expected_equality():
    c1 = UnExpected("'a'", 0, None)
    c2 = UnExpected("'b'", 1, None)
    assert Expected('x', [c1, c2]) == Expected('x', [c1, c2])
    assert Expected('x', [c1, c2]) != Expected('y', [c1, c2])


def test_altererror_equality():
    c1 = UnExpected("'a'", 0, None)
    c2 = UnExpected("'b'", 1, None)
    assert AlterError([c1, c2]) == AlterError([c1, c2])
    assert AlterError([c1, c2]) != AlterError([c1])


# --------------------------------------------------------------------------- #
# White-box: AlterError.join flattens
# --------------------------------------------------------------------------- #
def test_altererror_join_flattens_one_level():
    a = UnExpected("'a'", 0, None)
    b = UnExpected("'b'", 1, None)
    nested = AlterError([a, b])
    outer = AlterError([nested])
    joined = outer.join()
    assert joined.children == [a, b]


# --------------------------------------------------------------------------- #
# EOSError is a factory returning UnExpected('<EOS>', offset, user_state)
# --------------------------------------------------------------------------- #
def test_eoserror_is_unexpected_eos():
    e = EOSError(9, None)
    assert isinstance(e, UnExpected)
    assert e.value == '<EOS>'
    assert e.offset == 9
    assert '<EOS>' in str(e)


def test_eoserror_carries_user_state():
    e = EOSError(2, 'ST')
    assert isinstance(e, UnExpected)
    assert e.user_state == 'ST'


# --------------------------------------------------------------------------- #
# White-box: Expected.pretty rendering is structured (child count + indent)
# --------------------------------------------------------------------------- #
def test_expected_pretty_renders_label_and_children():
    a = UnExpected("'a'", 0, None)
    b = UnExpected("'b'", 1, None)
    e = Expected('alphanum', [a, b])
    out = e.pretty(pos_fn=lambda off: (1, off + 1))
    # Root line + two indented children.
    assert 'Expected alphanum' in out
    assert out.count('\n') >= 2  # label + 2 children
    assert '1:1' in out  # from a (offset 0)
    assert '1:2' in out  # from b (offset 1)


# --------------------------------------------------------------------------- #
# ParseErr base: str() delegates to pretty()
# --------------------------------------------------------------------------- #
def test_parseerr_str_calls_pretty():
    e = UnExpected("'z'", 0, None)
    # __str__ should equal pretty() with the instance's pos_fn (None -> offset).
    assert str(e) == e.pretty()


def test_parseerr_pos_position_with_and_without_pos_fn():
    assert ParseErr._pos(3, None) == 'offset 3'
    assert ParseErr._pos(3, lambda off: (2, 5)) == '2:5'
