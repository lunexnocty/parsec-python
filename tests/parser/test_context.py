"""Alias / leak tests for the mutable-Context backtracking model (Phase 3a).

A mutable, single-object context makes the *restore responsibility* the subtle
part: each choice combinator must rewind (offset + state) at exactly the right
points. These tests pin down the observable consequences — contrast `|` (alter,
restores) with `/` (fast_alter, commits), and check `~` (absent, always
restores) and `>>` (bind, propagates without restoring) plus state restoration.
"""

from parsec import item, tokens
from parsec.context import Context
from parsec.core import Fail, Okay, Parser
from parsec.error import UnExpected
from parsec.text import basic, parse_text
from parsec.text.context import TextState, TextStream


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
    r = parse_text(item.bind(lambda v: Parser.fail(UnExpected('nope', '1:1'))), 'a')
    assert isinstance(r.outcome, Fail)
    assert r.consumed == 1


def test_alter_restores_state_across_newline():
    # The failed branch crosses a newline (its state would be line 2); `|` must
    # restore the *state* too, so the winning branch ends on line 1. The context
    # is mutable and observable after `run`, so we read its final state directly.
    ctx = Context(TextStream('x\ny'), TextState())
    r = (basic.literal('x\nz') | basic.literal('x')).run(ctx)
    assert isinstance(r.outcome, Okay)
    assert r.outcome.value == 'x'
    assert r.consumed == 1
    assert isinstance(ctx.state, TextState)
    assert ctx.state.line == 1  # not 2 — the failed branch's line did not leak
