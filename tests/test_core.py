"""Tests for :mod:`parsec.core` — the core ``Parser`` type and its combinators.

Organized as one ``Test*`` class per responsibility area. Each class splits
**black-box** (parses through ``parse_text``; asserts user-visible values,
success/failure, trailing-operator preservation) and **white-box** sections
(``Result.consumed``, error tree structure, checkpoint/restore, RuntimeError
guards). The plan's "non-atomic wart" — ``where``/``eq`` consume-then-test —
is pinned in a dedicated white-box section inside ``TestFilter``.

Property-based tests (hypothesis) cover the monad/functor laws.

Techniques used per class are noted in each docstring.
"""

from __future__ import annotations

from typing import Callable, cast

import pytest
from hypothesis import given, settings, strategies as st

from parsec import item, tokens
from parsec.context import Context
from parsec.core import Fail, Parser, look
from parsec.error import AlterError, Expected, UnExpected
from parsec.text import basic, parse_text
from parsec.text.context import TextState, TextStream
from parsec.utils import curry

from tests.conftest import fail as fl  # noqa: N813 (alias to avoid clash)
from tests.conftest import ok


# --------------------------------------------------------------------------- #
# small parsing helpers
# --------------------------------------------------------------------------- #
def _digit_int() -> Parser[str, int]:
    return basic.digit.map(int)


def _add() -> Parser[str, Callable[[int], Callable[[int], int]]]:
    return cast(
        Parser[str, Callable[[int], Callable[[int], int]]],
        item.eq('+').map(lambda _: curry(lambda x, y: x + y)),
    )


def _sub() -> Parser[str, Callable[[int], Callable[[int], int]]]:
    return cast(
        Parser[str, Callable[[int], Callable[[int], int]]],
        item.eq('-').map(lambda _: curry(lambda x, y: x - y)),
    )


def _pow_() -> Parser[str, Callable[[int], Callable[[int], int]]]:
    return cast(
        Parser[str, Callable[[int], Callable[[int], int]]],
        item.eq('^').map(lambda _: curry(lambda x, y: x ** y)),
    )


# =========================================================================== #
# TestPrimitives — item / look / eos / tokens
#   Techniques: BVA (empty / single / many), white-box consumed assertions.
# =========================================================================== #
class TestPrimitives:
    # --- black-box -------------------------------------------------------- #
    def test_item_reads_one(self):
        assert ok(run(item, 'a')) == 'a'

    def test_item_fails_at_eos(self):
        assert isinstance(run(item, '').outcome, Fail)

    def test_look_previews_without_consuming(self):
        # look returns the next char but consumes nothing; a following item
        # still reads the same char (visible to the user).
        r = run(item & look, 'ab')
        assert ok(r) == ('a', 'b')

    def test_look_fails_at_eos(self):
        assert isinstance(run(look, '').outcome, Fail)

    def test_eos_succeeds_at_end(self):
        # `eos = item.absent()` — succeeds (None) at end-of-input.
        assert ok(run(item.absent(), '')) is None

    def test_eos_fails_when_input_remains(self):
        assert isinstance(run(item.absent(), 'x').outcome, Fail)

    def test_tokens_matches_sequence(self):
        assert ok(run(tokens('abc'), 'abcdef')) == ['a', 'b', 'c']

    def test_tokens_empty_matches_without_consuming(self):
        assert ok(run(tokens(''), 'xyz')) == []

    def test_tokens_mismatch_fails(self):
        assert isinstance(run(tokens('abc'), 'axc').outcome, Fail)

    # --- white-box: consumed ---------------------------------------------- #
    def test_item_consumed_is_1(self):
        assert run(item, 'a').consumed == 1

    def test_look_consumed_is_0(self):
        assert run(look, 'a').consumed == 0

    def test_tokens_consumed_equals_length(self):
        assert run(tokens('abc'), 'abcdef').consumed == 3

    def test_tokens_empty_consumed_0(self):
        assert run(tokens(''), 'xyz').consumed == 0


# =========================================================================== #
# TestMonadFunctorApply — bind / map / apply / pair / &
#   Techniques: black-box composition correctness; property-based monad &
#   functor laws; white-box consumed threading.
# =========================================================================== #
class TestMonadFunctorApply:
    # --- black-box -------------------------------------------------------- #
    def test_bind_threads_value(self):
        p = basic.digit.bind(lambda d: Parser.okay(d + '!'))
        assert ok(run(p, '5')) == '5!'

    def test_map_transforms_value(self):
        assert ok(run(basic.digit.map(int), '7')) == 7

    def test_pair_returns_tuple(self):
        assert ok(run(basic.digit.pair(basic.alpha), '1a')) == ('1', 'a')

    def test_ampersand_flattens_tuples(self):
        # & flattens nested tuples left-associatively.
        p = basic.digit & basic.alpha & basic.digit
        assert ok(run(p, '1a2')) == ('1', 'a', '2')

    def test_apply_applies_function_parser(self):
        pfn = Parser.okay(lambda x: x * 2)
        assert ok(run(basic.digit.map(int).apply(pfn), '4')) == 8

    # --- property-based: monad laws (left/right identity, associativity) -- #
    @given(st.text(alphabet='01', min_size=0, max_size=8))
    @settings(max_examples=50)
    def test_monad_left_identity(self, s):
        # return a >>= f  ==  f a   — Parser.okay(v).bind(f) behaves like f(v).
        v = 'X'
        f = lambda x: Parser.okay(x + '!')  # noqa: E731
        left = run(Parser.okay(v).bind(f), s)
        right = run(f(v), s)
        assert ok(left) == ok(right)

    @given(st.text(alphabet='01', min_size=0, max_size=8))
    @settings(max_examples=50)
    def test_monad_right_identity(self, s):
        # m >>= return  ==  m  — binding to Parser.okay preserves the value.
        m = basic.digit.default('0')  # always succeeds on any input
        left = run(m.bind(lambda v: Parser.okay(v)), s)
        right = run(m, s)
        assert ok(left) == ok(right)

    @given(st.text(alphabet='01', min_size=1, max_size=8))
    @settings(max_examples=50)
    def test_monad_associativity(self, s):
        # (m >>= f) >>= g  ==  m >>= (\x -> f x >>= g)
        m = basic.digit
        f = lambda d: Parser.okay(d.upper())  # noqa: E731
        g = lambda u: Parser.okay(u + u)  # noqa: E731
        left = run(m.bind(f).bind(g), s)
        right = run(m.bind(lambda x: f(x).bind(g)), s)
        # Both must agree on outcome kind and value.
        assert ok(left) == ok(right)

    # --- property-based: functor laws (identity, composition) ------------- #
    @given(st.text(alphabet='abc', min_size=0, max_size=5))
    @settings(max_examples=50)
    def test_functor_identity(self, s):
        p = basic.alpha.default('z')
        assert ok(run(p.map(lambda x: x), s)) == ok(run(p, s))

    @given(st.text(alphabet='abc', min_size=0, max_size=5))
    @settings(max_examples=50)
    def test_functor_composition(self, s):
        p = basic.alpha.default('a')
        f = str.upper
        g = lambda x: x + x  # noqa: E731
        left = run(p.map(f).map(g), s)
        right = run(p.map(lambda x: g(f(x))), s)
        assert ok(left) == ok(right)

    # --- white-box: consumed threading in bind ---------------------------- #
    def test_bind_success_consumed_accumulates(self):
        # item consumes 1, the continuation digit consumes 1 -> total 2.
        p = item.bind(lambda _v: basic.digit)
        assert run(p, 'a5').consumed == 2

    def test_bind_failure_carries_r1_consumed(self):
        # item consumes 1, the continuation fails with consumed 0; the bind
        # failure reports consumed 1 (the scalar an enclosing `|` rewinds by).
        p = item.bind(lambda _v: Parser.fail(UnExpected('nope', 1, None)))
        r = run(p, 'a')
        assert isinstance(r.outcome, Fail)
        assert r.consumed == 1


# =========================================================================== #
# TestChoice — alter / |, fast_alter /, otherwise, fast_otherwise
#   Techniques: decision table {alter, fast_alter} x {Ok, Fail-consumed>0,
#   Fail-consumed=0}; white-box consumed-driven restore boundary.
# =========================================================================== #
class TestChoice:
    # --- decision table --------------------------------------------------- #
    # (op, first outcome, expects_restore?, expects_alternative?, joined err?)
    @pytest.mark.parametrize(
        'use_fast, scenario',
        [
            (False, 'ok'),
            (False, 'fail-consumed'),
            (False, 'fail-empty'),
            (True, 'ok'),
            (True, 'fail-consumed'),
            (True, 'fail-empty'),
        ],
    )
    def test_choice_decision_table(self, use_fast, scenario):
        # First parser realizes each scenario:
        #   ok            : tokens('ab') on 'ab' -> succeeds, consumed 2.
        #   fail-consumed : tokens('ab') on 'ac' -> consumes 'a', fails consumed 1.
        #   fail-empty    : Parser.fail on any input -> fails consumed 0.
        # The second parser is always item.eq('a') (matches a leading 'a').
        p_second = item.eq('a')
        if use_fast:
            op = lambda a, b: a.fast_alter(b)  # noqa: E731
        else:
            op = lambda a, b: a.alter(b)  # noqa: E731

        if scenario == 'ok':
            r = run(op(tokens('ab'), p_second), 'ab')
            assert ok(r) == ['a', 'b']
            return

        if scenario == 'fail-empty':
            # First fails consumed 0; both alter and fast_alter try the alt.
            # Use input 'a' so the alt (eq 'a') succeeds.
            r = run(op(Parser.fail(UnExpected('nope', 0, None)), p_second), 'a')
            assert ok(r) == 'a'
            return

        # fail-consumed: tokens('ab') on 'ac' consumes 'a' then fails consumed 1.
        r = run(op(tokens('ab'), p_second), 'ac')
        if use_fast:
            # `/` commits on consumed>0: alt NOT tried, fails carrying consumed.
            assert isinstance(r.outcome, Fail)
            assert r.consumed == 2  # tokens consumed 'a'+'c' before failing
        else:
            # alter restores and tries the alt -> 'a' at offset 0.
            assert ok(r) == 'a'

    def test_otherwise_and_fast_otherwise_delegate(self):
        # otherwise()/fast_otherwise() are the public | and / entry points;
        # they widen the type but delegate to alter/fast_alter.
        a = basic.digit.otherwise(basic.alpha)
        assert ok(run(a, 'a')) == 'a'  # second branch
        b = basic.digit.fast_otherwise(basic.alpha)
        # digit on 'a': eq consumes 'a' then fails (non-atomic, consumed 1) ->
        # fast_otherwise commits; the alternative is NOT tried.
        assert isinstance(run(b, 'a').outcome, Fail)

    # --- white-box: consumed-driven restore boundary ---------------------- #
    def test_alter_restores_offset_on_consumed_failure(self):
        # tokens('ab') on 'ac': alter must rewind so item.eq('a') re-reads
        # offset 0 -> 'a' (not 'c' at offset 1).
        r = run(tokens('ab') | item.eq('a'), 'ac')
        assert ok(r) == 'a'
        assert r.consumed == 1

    def test_fast_alter_does_not_restore_on_consumed_failure(self):
        # `/` commits once input is consumed.
        r = run(tokens('ab') / item.eq('a'), 'ac')
        assert isinstance(r.outcome, Fail)
        assert r.consumed == 2  # tokens consumed 2 ('a','c') before failing

    def test_alter_joins_errors_when_both_fail(self):
        # Both branches fail with consumed 0 (Parser.fail); alter joins them
        # into an AlterError.
        p = Parser.fail(UnExpected('e1', 0, None)).alter(
            Parser.fail(UnExpected('e2', 0, None))
        )
        e = fl(run(p, ''))
        assert isinstance(e, AlterError)


# =========================================================================== #
# TestOptionality — maybe / default
# =========================================================================== #
class TestOptionality:
    def test_maybe_value_when_present(self):
        assert ok(run(basic.digit.maybe(), '5')) == '5'

    def test_maybe_none_when_absent(self):
        # digit on 'a' fails *consumed* (non-atomic) — but alter still rewinds
        # and the okay([]) branch wins, yielding None.
        assert ok(run(basic.digit.maybe(), 'a')) is None

    def test_default_value_when_absent(self):
        assert ok(run(basic.digit.default('X'), 'a')) == 'X'

    def test_default_value_when_present(self):
        assert ok(run(basic.digit.default('X'), '5')) == '5'

    # white-box
    def test_default_branch_consumed_zero(self):
        r = run(basic.digit.default('X'), 'a')
        # digit fails (consumed 1, rewound by alter) -> default branch consumed 0.
        assert r.consumed == 0


# =========================================================================== #
# TestSequence — prefix / suffix / between / ltrim / rtrim / trim
# =========================================================================== #
class TestSequence:
    def test_prefix_discards_prefix_result(self):
        # prefix runs the prefix, discards it, then this parser.
        p = basic.digit.prefix(basic.alpha)
        assert ok(run(p, 'a5')) == '5'

    def test_suffix_discards_suffix_result(self):
        p = basic.digit.suffix(basic.alpha)
        assert ok(run(p, '5a')) == '5'

    def test_between_discards_both(self):
        p = basic.digit.between(basic.alpha, basic.dot)
        assert ok(run(p, 'a5.')) == '5'

    def test_ltrim_skips_leading_ignore(self):
        p = basic.digit.ltrim(basic.blank)
        assert ok(run(p, '   5')) == '5'

    def test_rtrim_skips_trailing_ignore(self):
        p = basic.digit.rtrim(basic.blank)
        assert ok(run(p, '5   ')) == '5'

    def test_trim_skips_both(self):
        p = basic.digit.trim(basic.blank)
        assert ok(run(p, '  5  ')) == '5'

    # white-box: consumed accumulation
    def test_trim_consumed_includes_blanks(self):
        r = run(basic.digit.trim(basic.blank), '  5  ')
        assert r.consumed == 5  # 2 blanks + 1 digit + 2 blanks


# =========================================================================== #
# TestRepetition — some / many / repeat / sep_by / end_by / many_till
#   Techniques: BVA (n=0/1, empty input, exact, leftover); error-guessing
#   (zero-consuming parser -> RuntimeError guard).
# =========================================================================== #
class TestRepetition:
    # --- many / some ------------------------------------------------------ #
    def test_many_empty_yields_empty_list(self):
        assert ok(run(basic.digit.many(), 'abc')) == []

    def test_many_collects_matches(self):
        assert ok(run(basic.digit.many(), '123abc')) == ['1', '2', '3']

    def test_many_does_not_consume_first_non_match(self):
        # the failing attempt on 'a' is rewound — 'a' is left for the next parser.
        r = run(basic.digit.many() & basic.alpha, '123a')
        assert ok(r) == (['1', '2', '3'], 'a')

    def test_some_requires_one(self):
        assert isinstance(run(basic.digit.some(), 'abc').outcome, Fail)

    def test_some_collects_one_or_more(self):
        assert ok(run(basic.digit.some(), '12a')) == ['1', '2']

    # --- repeat ----------------------------------------------------------- #
    def test_repeat_zero_yields_empty(self):
        r = run(item.repeat(0), 'abc')
        assert ok(r) == []
        assert r.consumed == 0

    def test_repeat_one(self):
        assert ok(run(item.repeat(1), 'ab')) == ['a']

    def test_repeat_exact(self):
        assert ok(run(basic.digit.repeat(3), '1234')) == ['1', '2', '3']

    def test_repeat_runs_out_of_input(self):
        # asked for 3, only 1 digit available -> fails (consumed 1).
        r = run(basic.digit.repeat(3), '1xx')
        assert isinstance(r.outcome, Fail)

    # --- sep_by / end_by / many_till -------------------------------------- #
    def test_sep_by_requires_at_least_one_element(self):
        # sep_by is built as `head + (sep-prefix head)*`; the head runs first,
        # so a head failure (even consumed 0) propagates — [] cannot be produced
        # unless the head succeeds. (Docstring says "zero or more"; this pins
        # the actual current semantics.)
        p = Parser.fail(UnExpected('e', 0, None)).sep_by(basic.comma)
        assert isinstance(run(p, 'abc').outcome, Fail)

    def test_sep_by_single(self):
        assert ok(run(basic.digit.sep_by(basic.comma), '1')) == ['1']

    def test_sep_by_many(self):
        assert ok(run(basic.digit.sep_by(basic.comma), '1,2,3x')) == ['1', '2', '3']

    def test_sep_by_head_consumed_failure_propagates(self):
        # Non-atomic head (digit on ',') fails consumed 1 — sep_by does NOT wrap
        # the head in alter, so this propagates as a failure.
        r = run(basic.digit.sep_by(basic.comma), ',1')
        assert isinstance(r.outcome, Fail)

    def test_end_by_requires_trailing_sep(self):
        # end_by: each element MUST be followed by sep.
        p = basic.digit.end_by(basic.comma)
        assert ok(run(p, '1,2,')) == ['1', '2']
        # Without the trailing sep, the last element is not consumed.
        r = run(p & cast(Parser[str, str], item), '1,2')
        assert ok(r)[0] == ['1']

    def test_many_till_stops_at_end(self):
        p = basic.digit.many_till(basic.alpha)
        assert ok(run(p, '123a')) == ['1', '2', '3']

    # --- error guessing: zero-consuming parser triggers RuntimeError ------ #
    @pytest.mark.parametrize('factory', [
        lambda: Parser.okay('x').some(),
        lambda: Parser.okay('x').many(),
        lambda: Parser.okay('x').repeat(3),
    ])
    def test_zero_consume_repetition_raises_runtimeerror(self, factory):
        p = factory()
        with pytest.raises(RuntimeError):
            run(p, 'abc')

    def test_chainl1_zero_consume_operand_raises(self):
        # An operand that succeeds without consuming would loop forever;
        # chainl1's guard raises RuntimeError.
        p = Parser.okay(1).chainl1(_add())
        with pytest.raises(RuntimeError):
            run(p, '')


# =========================================================================== #
# TestChaining — chainl1 / chainr1 / chainl / chainr
#   Techniques: black-box left/right associativity, single operand, trailing
#   operator preservation, chainl/chainr with initial value; white-box
#   trailing-operator checkpoint/restore discard.
# =========================================================================== #
class TestChaining:
    def setup_method(self):
        self.chainl = _digit_int().chainl1(_add() | _sub())
        self.chainr = _digit_int().chainr1(_pow_())

    def test_chainl1_left_associative(self):
        # (8 - 3) - 2 == 3, not 8 - (3 - 2) == 7
        r = run(self.chainl, '8-3-2')
        assert ok(r) == 3
        assert r.consumed == 5

    def test_chainr1_right_associative(self):
        # 2 ^ (3 ^ 2) == 512, not (2 ^ 3) ^ 2 == 64
        r = run(self.chainr, '2^3^2')
        assert ok(r) == 512
        assert r.consumed == 5

    def test_chainl1_single_operand(self):
        r = run(self.chainl, '5')
        assert ok(r) == 5
        assert r.consumed == 1

    def test_chainl1_trailing_operator_left_behind(self):
        # "1+2+" yields 3, consumed 3 — the trailing '+' stays for an outer parser.
        r = run(self.chainl, '1+2+')
        assert ok(r) == 3
        assert r.consumed == 3

    def test_chainr1_trailing_operator_left_behind(self):
        r = run(self.chainr, '2^3^')
        assert ok(r) == 8
        assert r.consumed == 3

    # --- chainl / chainr with initial value (zero occurrences -> initial) - #
    def test_chainl_initial_when_zero_occurrences(self):
        # When the operand never matches, chainl yields the initial value.
        p = _digit_int().chainl(_add() | _sub(), 0)
        assert ok(run(p, 'abc')) == 0

    def test_chainr_initial_when_zero_occurrences(self):
        p = _digit_int().chainr(_pow_(), 1)
        assert ok(run(p, 'abc')) == 1

    def test_chainl_initial_then_chain(self):
        p = _digit_int().chainl(_add() | _sub(), 0)
        assert ok(run(p, '1-2-3')) == -4  # 0 - 1 - 2 - 3

    # --- white-box: trailing-operator checkpoint/restore ------------------ #
    def test_chainl1_trailing_op_is_restored(self):
        # The trailing '+' is rewound (checkpoint/restore) and left for outer.
        p = self.chainl & item.eq('+')
        assert ok(run(p, '1+2+')) == (3, '+')


# =========================================================================== #
# TestFilter — where / eq / neq / range
#   Black-box: predicate / equality / inequality / range. White-box section
#   pins the KNOWN non-atomic wart (consume-then-test): a mismatch reports
#   consumed==1, with offset pointing at the bad char (tell - consumed).
# =========================================================================== #
class TestFilter:
    # --- black-box -------------------------------------------------------- #
    def test_where_passes_predicate(self):
        p = item.where(lambda c: c == 'a')
        assert ok(run(p, 'a')) == 'a'

    def test_where_fails_predicate(self):
        p = item.where(lambda c: c == 'a')
        assert isinstance(run(p, 'b').outcome, Fail)

    def test_eq_matches(self):
        assert ok(run(item.eq('a'), 'a')) == 'a'

    def test_eq_rejects(self):
        assert isinstance(run(item.eq('a'), 'b').outcome, Fail)

    def test_neq_accepts_unequal(self):
        assert ok(run(item.neq('a'), 'b')) == 'b'

    def test_neq_rejects_equal(self):
        assert isinstance(run(item.neq('a'), 'a').outcome, Fail)

    def test_range_accepts_member(self):
        assert ok(run(item.range('01'), '1')) == '1'

    def test_range_rejects_nonmember(self):
        assert isinstance(run(item.range('01'), '2').outcome, Fail)

    # --- white-box: KNOWN non-atomic wart --------------------------------- #
    # `where`/`eq`/`neq`/`range` consume first, then test the predicate. A
    # mismatch therefore reports consumed == 1 (not 0), and the error offset
    # points at the start of the consumed value (tell - consumed), not past it.
    def test_where_failure_is_non_atomic_consumed_1(self):
        r = run(item.where(lambda c: c == 'a'), 'b')
        assert isinstance(r.outcome, Fail)
        assert r.consumed == 1  # known wart — see docstring

    def test_where_failure_offset_points_at_bad_char(self):
        r = run(basic.digit, 'a')
        e = fl(r)
        assert isinstance(e, UnExpected)
        # offset = tell(1) - consumed(1) = 0 -> the bad char 'a' itself.
        assert e.offset == 0
        assert e.value == repr('a')

    def test_where_failure_error_carries_state_snapshot(self):
        # The error's user_state is the snapshot at the failure point.
        r = run(basic.digit, 'a')
        e = fl(r)
        assert isinstance(e, UnExpected)
        assert e.user_state is not None


# =========================================================================== #
# TestNegation — absent / ~
#   Techniques: decision table inner{Ok,Fail} x inner consumed -> ~p always
#   restores and consumes 0. Black-box: lookahead preserves next char.
# =========================================================================== #
class TestNegation:
    # --- decision table --------------------------------------------------- #
    @pytest.mark.parametrize(
        'inner_succeeds, inner_consumed',
        [
            (True, 1),   # inner ok, consumed -> ~p fails (restored, consumed 0)
            (False, 0),  # inner fail, consumed 0 -> ~p ok (None)
            (False, 1),  # inner fail, consumed 1 -> ~p ok (None), restored
        ],
    )
    def test_absent_decision_table_always_restores_consumed_0(self, inner_succeeds, inner_consumed):
        if inner_succeeds:
            inner = item  # reads one, succeeds
            r = run(~inner, 'a')
            assert isinstance(r.outcome, Fail)
        else:
            if inner_consumed == 0:
                inner = Parser.fail(UnExpected('e', 0, None))
            else:
                # tokens('ab') on 'ax': consumes 'a', fails on 'x' (consumed 1+).
                inner = tokens('ab')
            r = run(~inner, 'ax')
            assert ok(r) is None
        # ALWAYS consumed 0 regardless of inner.
        assert r.consumed == 0

    # --- black-box: lookahead preserves next char ------------------------- #
    def test_negation_lookahead_does_not_consume(self):
        # ~item on 'a' fails (item succeeds), but restores; a following item
        # still reads 'a'. (When ~ succeeds — input absent — same story.)
        r = run((~tokens('ab')) & item.eq('a'), 'ax')
        assert ok(r) == (None, 'a')


# =========================================================================== #
# TestLabel — label
# =========================================================================== #
class TestLabel:
    def test_label_wraps_failure_message(self):
        p = (basic.digit | basic.alpha).label('alphanum')
        e = fl(run(p, '_'))
        assert isinstance(e, Expected)
        assert e.value == 'alphanum'

    # white-box
    def test_label_preserves_consumed(self):
        # Parser.fail has consumed 0; label preserves that.
        p = Parser.fail(UnExpected('e', 0, None)).label('thing')
        r = run(p, '')
        assert isinstance(r.outcome, Fail)
        assert r.consumed == 0


# =========================================================================== #
# TestRecursion — define
# =========================================================================== #
class TestRecursion:
    def test_define_recursive_grammar_parens(self):
        # A recursive grammar: balanced parens around an item.
        #   node := item | '(' node ')'
        node = Parser()
        inner = item.eq('x') | node.between(basic.l_round, basic.r_round)
        node.define(inner)

        assert ok(run(node, 'x')) == 'x'
        assert ok(run(node, '(x)')) == 'x'
        assert ok(run(node, '((x))')) == 'x'

    # white-box
    def test_undefined_parser_run_raises(self):
        p: Parser[str, str] = Parser()
        ctx: Context[str] = Context(TextStream('a'), TextState())
        with pytest.raises(RuntimeError, match='UnDefined Parser'):
            p.run(ctx)


# =========================================================================== #
# TestLift — Parser.okay / Parser.fail
# =========================================================================== #
class TestLift:
    def test_okay_succeeds_consumed_0(self):
        r = run(Parser.okay(42), 'abc')
        assert ok(r) == 42
        assert r.consumed == 0

    def test_okay_ignores_input(self):
        # Parser.okay never reads; it always returns its value.
        assert ok(run(Parser.okay('v'), '')) == 'v'

    def test_fail_fails_consumed_0(self):
        r = run(Parser.fail(UnExpected('e', 0, None)), 'abc')
        assert isinstance(r.outcome, Fail)
        assert r.consumed == 0


# =========================================================================== #
# TestLongInputNoRecursion — single parametrized case covering the old
# test_long_input.py's 6 highly-overlapping cases.
# =========================================================================== #
class TestLongInputNoRecursion:
    @pytest.mark.parametrize(
        'kind',
        ['many', 'some', 'repeat', 'chainl1', 'chainr1', 'sep_by', 'tokens', 'blanks', 'identifier', 'number'],
    )
    def test_long_input_no_recursion_and_correct(self, kind):
        n = 3000  # well above CPython's default recursion limit (1000)
        if kind == 'many':
            r = run(basic.digit.many(), '1' * n)
            assert ok(r) == ['1'] * n and r.consumed == n
        elif kind == 'some':
            r = run(basic.digit.some(), '1' * n)
            assert ok(r) == ['1'] * n and r.consumed == n
        elif kind == 'repeat':
            r = run(item.repeat(n), '1' * n)
            assert ok(r) == ['1'] * n and r.consumed == n
        elif kind == 'chainl1':
            p = _digit_int().chainl1(_add())
            r = run(p, '+'.join(['1'] * n))
            assert ok(r) == n and r.consumed == 2 * n - 1
        elif kind == 'chainr1':
            p = _digit_int().chainr1(_pow_())
            r = run(p, '^'.join(['1'] * n))
            assert ok(r) == 1 and r.consumed == 2 * n - 1
        elif kind == 'sep_by':
            p = basic.digit.sep_by(basic.comma)
            r = run(p, ','.join(['1'] * n))
            assert ok(r) == ['1'] * n and r.consumed == 2 * n - 1
        elif kind == 'tokens':
            r = run(tokens('a' * n), 'a' * n)
            assert ok(r) == ['a'] * n and r.consumed == n
        elif kind == 'blanks':
            r = run(basic.blanks, ' ' * n)
            assert ok(r) == ' ' * n and r.consumed == n
        elif kind == 'identifier':
            r = run(basic.identifier, 'a' * n)
            assert ok(r) == 'a' * n and r.consumed == n
        elif kind == 'number':
            r = run(basic.number, '1' * n)
            assert ok(r) == int('1' * n) and r.consumed == n


# --------------------------------------------------------------------------- #
# helpers / imports used inside TestPrimitives.test_look_consumed_is_0
# --------------------------------------------------------------------------- #
def run(p, text: str):
    """Local shorthand kept here too so class bodies read cleanly.

    Untyped on purpose: ``Parser`` is invariant in ``R``, so a strict
    ``Parser[str, object]`` annotation would reject the concrete subtypes
    (``Parser[str, int]`` etc.) used by the parametrized cases above.
    """
    return parse_text(p, text)
