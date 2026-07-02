"""Tests for :func:`parsec.utils.curry`.

Techniques: EP (equivalence classes over arity 1..9), BVA (boundary arity 0,
exactly-full, over-full), white-box (``@wraps`` preserves ``__name__``;
``co_argcount`` is the source of truth for the threshold).
"""

from __future__ import annotations

import pytest

from parsec.utils import curry


# --------------------------------------------------------------------------- #
# EP: arity 1..9 — each curry is progressively partial-able, then callable
# --------------------------------------------------------------------------- #
@pytest.mark.parametrize('arity', list(range(1, 10)))
def test_curry_arity_1_to_9_partial_and_full(arity):
    sentinel = object()

    def fn(*args):
        return (sentinel, args)

    fn.__code__  # noqa: B018 (sanity: the function has a __code__ object)

    # Build a function whose positional arg count is exactly `arity`.
    src = f"def f({', '.join(f'a{i}' for i in range(arity))}):\n    return ({', '.join(f'a{i}' for i in range(arity))},)\n"
    ns: dict = {}
    exec(src, ns)
    f = ns['f']
    c = curry(f)  # type: ignore[call-overload]  # exec-built fn has no static signature

    cur = c
    # Partially apply arity-1 args; each intermediate step is callable.
    for i in range(arity - 1):
        cur = cur(i)
        assert callable(cur)
    # Final argument triggers full evaluation.
    out = cur(arity - 1)
    assert out == tuple(range(arity))


# --------------------------------------------------------------------------- #
# BVA: arity 0 — co_argcount==0 means full application immediately
# --------------------------------------------------------------------------- #
def test_curry_zero_arg_immediate():
    # co_argcount==0 is below the declared overloads (1..9), but the runtime
    # implementation accepts it; cast to satisfy the static overload set.
    def f():
        return 'done'

    c = curry(f)  # type: ignore[call-overload]
    # No args at all: curried() sees len(args) >= 0 already, returns fn().
    assert c() == 'done'


# --------------------------------------------------------------------------- #
# BVA: exactly full application in one call
# --------------------------------------------------------------------------- #
def test_curry_full_application_in_one_call():
    @curry
    def f(a, b, c):
        return (a, b, c)

    assert f(1, 2, 3) == (1, 2, 3)  # type: ignore[call-overload]  # full-in-one-call is valid at runtime


# --------------------------------------------------------------------------- #
# BVA: over-full application — extra positional args are passed through to fn
# --------------------------------------------------------------------------- #
def test_curry_extra_args_pass_through():
    @curry
    def f(a, b):
        return (a, b)

    # `co_argcount == 2`, so passing 3 args takes the `len(args) >= expected`
    # branch and calls fn(*args) — Python raises the typical TypeError.
    # (The 2-arg overload only allows 1 arg at a time statically; ignore.)
    with pytest.raises(TypeError):
        f(1, 2, 3)  # type: ignore[call-overload]


# --------------------------------------------------------------------------- #
# White-box: @wraps preserves __name__; threshold is fn.__code__.co_argcount
# --------------------------------------------------------------------------- #
def test_curry_preserves_name_via_wraps():
    def my_func(a, b):
        return a + b

    c = curry(my_func)
    assert c.__name__ == 'my_func'


def test_curry_threshold_uses_co_argcount():
    def f(a, b, c):
        return (a, b, c)

    c = curry(f)
    # The threshold is exactly fn.__code__.co_argcount (3 here).
    assert f.__code__.co_argcount == 3
    partial = c(1)  # one arg, still partial
    assert callable(partial)
    assert partial(2)(3) == (1, 2, 3)
