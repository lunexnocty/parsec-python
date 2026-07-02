"""Tests for :mod:`parsec.context` (``Context`` / ``IState`` / ``ValueState`` /
``IStream``).

Techniques:

* **State-transition** — ``checkpoint()`` snapshots ``(offset, state)``;
  after mutating offset and state, ``restore()`` returns to the snapshot.
* **White-box** — ``checkpoint()`` returns ``(tell, state.snapshot())``;
  ``restore()`` rebinds ``stream.seek(offset)`` and ``state`` in place, and
  returns ``self`` (identity).
* ``ValueState.snapshot()`` is zero-copy (returns ``self``).
* ``CounterState`` (a mutable user state) is the strongest test of restore: the
  snapshot must be an *independent copy*, reinstated wholesale on rewind.
* ``IStream`` / ``IState`` are abstract — instantiating a subclass that doesn't
  implement every abstractmethod raises ``TypeError``.
"""

from __future__ import annotations

from typing import cast

import pytest

from parsec.context import Context, IState, IStream, ValueState
from parsec.text.context import TextStream


# --------------------------------------------------------------------------- #
# ValueState.snapshot is zero-copy
# --------------------------------------------------------------------------- #
def test_value_state_snapshot_returns_self():
    s = ValueState()
    assert s.snapshot() is s


# --------------------------------------------------------------------------- #
# Context.checkpoint / restore: state-transition (offset + state)
# --------------------------------------------------------------------------- #
def test_checkpoint_captures_offset_and_state_snapshot():
    # checkpoint() == (stream.tell(), state.snapshot()) — white-box.
    stream = TextStream('hello')
    ctx = Context(stream, ValueState())
    tok = ctx.checkpoint()
    assert tok == (0, ctx.state.snapshot())


def test_restore_resets_offset_after_advance():
    stream = TextStream('hello')
    ctx = Context(stream, ValueState())
    tok = ctx.checkpoint()
    ctx.stream.read(3)
    assert ctx.stream.tell() == 3

    returned = ctx.restore(tok)
    # restore() returns self (identity) so callers may rebind uniformly.
    assert returned is ctx
    # restore() rebinds ctx.stream to a fresh seek(0) view over the same buffer.
    assert ctx.stream.tell() == 0


def test_restore_resets_user_state_to_snapshot():
    # A mutable user state: snapshot() returns an independent copy; restore
    # reinstates that copy wholesale even after in-place mutation.
    class CounterState(IState[int]):
        def __init__(self, n: int = 0):
            self.n = n

        def snapshot(self) -> 'CounterState':
            return CounterState(self.n)

        def __eq__(self, other: object):
            return isinstance(other, CounterState) and self.n == other.n

        def __hash__(self):
            return hash(('CounterState', self.n))

        def __repr__(self):
            return f'CounterState({self.n})'

    stream = TextStream('ab')
    state = CounterState(0)
    # State type is opaque to Context at runtime; use Any for the test's
    # CounterState (a user IState) — Context[str] would expect IState[str].
    ctx: Context[str] = Context(stream, state)  # type: ignore[arg-type]

    tok = ctx.checkpoint()
    # Mutate state in place, then restore — the snapshot's n=0 must come back.
    state.n = 99
    assert cast(CounterState, ctx.state).n == 99
    ctx.restore(tok)
    assert isinstance(ctx.state, CounterState)
    assert cast(CounterState, ctx.state).n == 0


# --------------------------------------------------------------------------- #
# White-box: restore rebinds stream.seek(offset) and state in place
# --------------------------------------------------------------------------- #
def test_restore_rebinds_stream_and_state_in_place():
    stream = TextStream('hello')
    ctx: Context[str] = Context(stream, ValueState())
    tok = ctx.checkpoint()
    # Move the stream forward; the captured token still references offset 0.
    ctx.stream.read(2)
    # After restore, ctx.stream must be a seek(0) view over the same buffer.
    ctx.restore(tok)
    assert ctx.stream.tell() == 0
    assert ctx.stream.read(1) == ['h']


# --------------------------------------------------------------------------- #
# IStream / IState are abstract
# --------------------------------------------------------------------------- #
def test_instantiate_incomplete_istream_raises_typeerror():
    with pytest.raises(TypeError):
        IStream()  # type: ignore[abstract]


def test_instantiate_incomplete_istate_raises_typeerror():
    with pytest.raises(TypeError):
        IState()  # type: ignore[abstract]


def test_instantiate_context_value_state_ok():
    # ValueState implements snapshot() — concrete, instantiable.
    v = ValueState()
    assert v.snapshot() is v
