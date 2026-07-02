"""Shared test helpers for the parsec test suite.

Provides:

* ``ok(result)`` / ``fail(result)`` — narrow a ``Result`` to its value or error
  with an ``isinstance`` assertion (so pyright sees the type and test failures
  point at the outcome, not at a downstream attribute access).
* ``run(p, text)`` — shorthand for ``parse_text(p, text)``.
* Hypothesis strategies (``small_text``, ``digit_str``, ``ident_str``,
  ``leaf_parser``, ``pure_fn``) for the property-based tests in ``test_core``.
* The ``chunk_sources`` parametrize fixture: the same text fed to
  ``TextStream`` as a ``str``, a ``list[str]`` of 1-char chunks, an
  ``io.StringIO``, and a 1-char generator. Stream-equivalence tests across
  these four forms live in ``test_text_context``.
"""

from __future__ import annotations

import io
from typing import Any

import pytest
from hypothesis import strategies as st

from parsec.core import Fail, Okay, Parser, Result
from parsec.text import parse_text


# --------------------------------------------------------------------------- #
# result narrowing helpers
# --------------------------------------------------------------------------- #
def ok(result: Result[Any, Any]) -> Any:
    """Assert ``result`` is ``Okay`` and return its value."""
    assert isinstance(result.outcome, Okay), f'expected Okay, got {result.outcome!r}'
    return result.outcome.value


def fail(result: Result[Any, Any]) -> Any:
    """Assert ``result`` is ``Fail`` and return its error."""
    assert isinstance(result.outcome, Fail), f'expected Fail, got {result.outcome!r}'
    return result.outcome.error


def run(p: Parser[str, Any], text: str) -> Result[str, Any]:
    """Run ``p`` on ``text`` via the high-level ``parse_text`` entry point."""
    return parse_text(p, text)


# --------------------------------------------------------------------------- #
# hypothesis strategies
# --------------------------------------------------------------------------- #
# A small, well-behaved ascii subset (no newlines, no quotes) — keeps generated
# parsers deterministic and avoids unicode edge cases that aren't the focus of
# the property tests.
small_text = st.text(alphabet='abcABC012', min_size=0, max_size=20)
digit_str = st.text(alphabet='0123456789', min_size=1, max_size=10)
ident_str = st.from_regex(r'[A-Za-z_][A-Za-z0-9_]*', fullmatch=True)
pure_fn = st.sampled_from([str.upper, str.lower, lambda s: s, lambda s: s + s])


def leaf_parser() -> Parser[str, str]:
    """Build a small leaf parser from item/digit/literal — used by property
    tests as a non-trivial parser whose behaviour is independently checkable."""
    from parsec.text import basic

    return basic.digit | basic.alpha


# --------------------------------------------------------------------------- #
# chunk_sources parametrize: feed the same text through 4 source shapes
# --------------------------------------------------------------------------- #
def _one_char_chunks(text: str):
    for ch in text:
        yield ch


def _chunk_sources(text: str):
    """Return the four legal ``TextStream`` source forms for ``text``."""
    from parsec.text.context import TextStream

    return [
        TextStream(text),
        TextStream(list(text)),
        TextStream(io.StringIO(text)),
        TextStream(_one_char_chunks(text)),
    ]


@pytest.fixture(params=['str', 'list', 'stringio', 'generator'])
def chunk_source(request, monkeypatch):
    """Parametrized fixture: yields a factory ``text -> TextStream`` for each
    of the four source shapes. Used by stream-consistency tests."""
    from parsec.text.context import TextStream

    def make(text: str) -> TextStream:
        if request.param == 'str':
            return TextStream(text)
        if request.param == 'list':
            return TextStream(list(text))
        if request.param == 'stringio':
            return TextStream(io.StringIO(text))
        return TextStream(_one_char_chunks(text))

    return make


# Re-exported for tests that want the raw 4-form list (parametrize-free).
_chunk_sources_fn = _chunk_sources
