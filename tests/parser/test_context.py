"""Alias / leak tests for the mutable-Context backtracking model (Phase 3a/4).

A mutable, single-object context makes the *restore responsibility* the subtle
part: each choice combinator must rewind (offset + state) at exactly the right
points. These tests pin down the observable consequences — contrast `|` (alter,
restores) with `/` (fast_alter, commits), and check `~` (absent, always
restores) and `>>` (bind, propagates without restoring) plus user-state
restoration across a failed branch.
"""

from parsec import item, tokens
from parsec.context import Context, IState
from parsec.core import Fail, Okay, Parser, Result
from parsec.error import UnExpected
from parsec.text import parse_text
from parsec.text.context import TextStream


def test_alter_restores_offset_on_consumed_failure():
    # tokens('ab') on 'ac' consumes 'a','c' then fails (non-atomic eq); `|` must
    # rewind so item.eq('a') re-reads from offset 0 -> 'a' (not 'c' at offset 1).
    r = parse_text(tokens('ab') | item.eq('a'), 'ac')
    assert isinstance(r.outcome, Okay)
    assert r.outcome.value == 'a'
    assert r.consumed == 1


def test_fast_alter_does_not_restore():
    # `/` commits once input is consumed: tokens('ab') consumed 2 -> the whole
    # fails with consumed 2; the alternative is never tried and nothing rewinds.
    r = parse_text(tokens('ab') / item.eq('a'), 'ac')
    assert isinstance(r.outcome, Fail)
    assert r.consumed == 2


def test_absent_always_restores():
    # ~(tokens('ab')) on 'ax': inner fails after consuming 2; `~` restores to
    # offset 0 and succeeds (None), so the following item.eq('a') reads 'a'.
    r = parse_text(~tokens('ab') & item.eq('a'), 'ax')
    assert isinstance(r.outcome, Okay)
    assert r.outcome.value == (None, 'a')
    assert r.consumed == 1


def test_absent_is_consume_free_when_inner_succeeds():
    # ~item on 'a': inner succeeds, `~` fails having consumed nothing (restored).
    r = parse_text(item.absent(), 'a')
    assert isinstance(r.outcome, Fail)
    assert r.consumed == 0


def test_bind_failure_threads_consumed():
    # item consumes 1, the continuation fails with consumed 0; the bind failure
    # carries consumed 1 — the scalar an enclosing `|` would rewind by.
    r = parse_text(item.bind(lambda v: Parser.fail(UnExpected('nope', 1, None))), 'a')
    assert isinstance(r.outcome, Fail)
    assert r.consumed == 1


def test_alter_restores_user_state_on_failed_branch():
    # `|` must restore the user *state* (not just the offset) on a failed,
    # consumed branch. We use a custom mutable counter state: the failing branch
    # bumps it; the winning branch must see the pre-bump value (the snapshot
    # captured at the checkpoint is an independent copy, reinstated by restore).
    class CounterState(IState[str]):
        def __init__(self, n: int = 0):
            self.n = n

        def snapshot(self) -> 'CounterState':
            return CounterState(self.n)  # independent copy

        def __eq__(self, other: object):
            return isinstance(other, CounterState) and self.n == other.n

        def __hash__(self):
            return hash(('CounterState', self.n))

        def __repr__(self):
            return f'CounterState({self.n})'

    seen: list[int] = []

    @Parser
    def bump(ctx: Context[str]) -> 'Result[str, str]':
        # Mutate the user state in place: bump the counter, consume one char.
        assert isinstance(ctx.state, CounterState)
        ctx.state.n += 1
        v = ctx.stream.read().pop()
        return Result[str, str].okay(v, 1)

    @Parser
    def observe(ctx: Context[str]) -> 'Result[str, str]':
        assert isinstance(ctx.state, CounterState)
        seen.append(ctx.state.n)
        v = ctx.stream.read().pop()
        return Result[str, str].okay(v, 1)

    ctx: Context[str] = Context(TextStream('ab'), CounterState(0))
    # (bump >> fail-after-bump) | observe  — bump reads 'a' (n->1), then
    # tokens('z') on 'b' fails consumed 1, alter restores to offset 0 / n=0,
    # and `observe` reads 'a' seeing n==0.
    p = bump.bind(lambda _v: tokens('z')) | observe
    r = p.run(ctx)
    assert isinstance(r.outcome, Okay)
    assert seen == [0]  # the winning branch saw the *restored* counter, not 1
    assert isinstance(ctx.state, CounterState)
    assert ctx.state.n == 0  # observe only reads; the failed branch's bump did not leak
