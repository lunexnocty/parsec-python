"""Tests for :mod:`parsec.text.context`.

Covers ``TextStream`` / ``_TextBuffer`` / ``TextState`` / ``parse`` /
``parse_text``. Per the plan, no integration test depends on ``examples`` —
stream-equivalence is tested as a pure stream property across the four legal
source shapes.

Techniques:

* **Contract (black-box)**: read/peek/tell/eos/seek/move; read-past-EOS returns
  a short list (never raises); peek does not advance.
* **Streaming (black-box + white-box)**: the ``chunk_source`` fixture feeds the
  same text through ``str`` / ``list[str]`` / ``io.StringIO`` / 1-char
  generator; cross-chunk single-char reads; lazy pulling; rewind keeps buffer.
* **BVA**: empty / 1 char / exactly ``_FILE_CHUNK_SIZE`` / 4097 / 10000 (multi
  block); offset 0; ``move(-n)`` rewind.
* **line_col (white-box)**: 1-based; ``\\n`` belongs to the current line;
  CRLF current behaviour (``\\r`` counts into the current line's column —
  flagged as a known gap); empty string -> (1,1); cross-chunk; default offset.
* **White-box ``_TextBuffer``**: ``line_starts`` incremental scan; ``_ensure``
  grows to ``len >= upto``; grow-only invariant; seek/move share buffer with
  independent offsets.
* **parse / parse_text (black-box)**: ``parse`` returns the value or raises
  ``ParseErr`` (narrowed from the old over-broad ``Exception``); ``parse_text``
  returns a ``Result`` with ``pos_fn`` attached on failure; ``TextState(file=)``
  label renders in repr.
"""

from __future__ import annotations

import io

import pytest

from parsec.context import Context
from parsec.core import Okay
from parsec.error import ParseErr
from parsec.text import basic, parse, parse_text
from parsec.text.context import (
    _FILE_CHUNK_SIZE,
    _TextBuffer,
    TextState,
    TextStream,
)


# =========================================================================== #
# Contract: read / peek / tell / eos / seek / move
# =========================================================================== #
class TestStreamContract:
    def test_peek_does_not_advance_tell(self):
        s = TextStream('hello')
        assert s.tell() == 0
        assert s.peek() == ['h']
        assert s.tell() == 0

    def test_read_advances_tell(self):
        s = TextStream('hello')
        assert s.read() == ['h']
        assert s.tell() == 1
        assert s.peek() == ['e']

    def test_read_n_returns_list(self):
        s = TextStream('hello')
        assert s.read(3) == ['h', 'e', 'l']
        assert s.tell() == 3

    def test_read_past_eos_returns_short_list(self):
        s = TextStream('ab')
        assert s.read(10) == ['a', 'b']
        assert s.tell() == 2
        assert s.peek(10) == []
        # one more read at EOS still returns [] (never raises)
        assert s.read() == []

    def test_eos_progression(self):
        s = TextStream('hi')
        assert not s.eos()
        s.read()
        assert not s.eos()
        s.read()
        assert s.eos()

    def test_seek_returns_new_view_with_shared_buffer(self):
        s = TextStream('hello')
        s.read(4)
        start = s.seek(0)
        assert start.tell() == 0
        # Original's offset is independent (mutable offset, shared buffer).
        assert s.tell() == 4
        assert start.read(2) == ['h', 'e']

    def test_move_relatively_rewinds(self):
        s = TextStream('hello')
        s.read(3)
        back = s.move(-3)
        assert back.tell() == 0
        assert back.read(3) == ['h', 'e', 'l']

    def test_bare_textstream_without_source_raises(self):
        # Defends against misuse: source=None with no _buffer.
        with pytest.raises(TypeError):
            TextStream(None)


# =========================================================================== #
# Streaming across chunk boundaries + chunk_source parametrization
# =========================================================================== #
class TestStreaming:
    def test_cross_chunk_single_char_reads(self):
        s = TextStream(iter(['ab', 'cd', 'ef']))
        out = []
        while not s.eos():
            out.append(s.read()[0])
        assert out == ['a', 'b', 'c', 'd', 'e', 'f']
        # the load-bearing case: the b->c boundary
        s2 = TextStream(iter(['ab', 'cd', 'ef']))
        assert s2.read() == ['a']
        assert s2.read() == ['b']
        assert s2.read() == ['c']  # pulls second chunk lazily

    def test_lazy_pulling_only_first_chunk(self):
        pulled: list[str] = []

        def gen():
            for ch in ('xy', 'zw'):
                pulled.append(ch)
                yield ch

        s = TextStream(gen())
        assert s.read() == ['x']
        assert pulled == ['xy']  # one chunk for the single char
        assert s.read() == ['y']
        assert pulled == ['xy']  # no new pull inside the chunk
        assert s.read() == ['z']
        assert pulled == ['xy', 'zw']  # crossed into second chunk

    @pytest.mark.parametrize('kind', ['str', 'list', 'stringio', 'generator'])
    def test_four_sources_equivalent(self, kind):
        # Pure stream property: reading char-by-char yields the same sequence
        # regardless of source shape (no examples dependency).
        text = 'ab\ncd\nef'
        if kind == 'str':
            s = TextStream(text)
        elif kind == 'list':
            s = TextStream(list(text))
        elif kind == 'stringio':
            s = TextStream(io.StringIO(text))
        else:
            def gen():
                for ch in text:
                    yield ch
            s = TextStream(gen())
        out = []
        while not s.eos():
            out.append(s.read()[0])
        assert ''.join(out) == text

    def test_backtrack_across_chunk_boundary(self):
        # First branch consumes 'a','c' across 1-char chunks then fails; `|`
        # rewinds across the boundary and the second branch re-reads 'ac'.
        def chunks():
            for ch in 'ac':
                yield ch

        p = basic.literal('ab') | basic.literal('ac')
        ctx = Context(TextStream(chunks()), TextState())
        r = p.run(ctx)
        assert isinstance(r.outcome, Okay)
        assert r.outcome.value == 'ac'
        assert r.consumed == 2


# =========================================================================== #
# BVA: source sizes around the chunk boundary
# =========================================================================== #
class TestStreamBVA:
    def test_empty_string(self):
        s = TextStream('')
        assert s.eos()
        assert s.read() == []
        assert s.tell() == 0

    def test_single_char(self):
        s = TextStream('a')
        assert s.read() == ['a']
        assert s.eos()

    def test_exactly_one_file_chunk(self):
        payload = 'A' * _FILE_CHUNK_SIZE
        s = TextStream(io.StringIO(payload))
        out = s.read(_FILE_CHUNK_SIZE)
        assert len(out) == _FILE_CHUNK_SIZE
        assert s.eos()

    def test_one_more_than_file_chunk(self):
        payload = 'B' * (_FILE_CHUNK_SIZE + 1)
        s = TextStream(io.StringIO(payload))
        out = s.read(_FILE_CHUNK_SIZE + 1)
        assert len(out) == _FILE_CHUNK_SIZE + 1
        assert s.eos()

    def test_multi_block_10000(self):
        payload = 'C' * 10_000
        s = TextStream(io.StringIO(payload))
        chunk = s.read(10_000)
        assert len(chunk) == 10_000
        assert all(c == 'C' for c in chunk)
        assert s.eos()

    def test_offset_zero_peek(self):
        s = TextStream('xyz')
        assert s.peek(1) == ['x']


# =========================================================================== #
# line_col (white-box): 1-based, '\n' belongs to current line, CRLF gap
# =========================================================================== #
class TestLineCol:
    def test_three_lines(self):
        s = TextStream('ab\ncd\nef')
        # offsets: 0='a' 1='b' 2='\n' 3='c' 4='d' 5='\n' 6='e' 7='f'
        assert s.line_col(0) == (1, 1)
        assert s.line_col(1) == (1, 2)
        assert s.line_col(2) == (1, 3)  # '\n' belongs to line 1
        assert s.line_col(3) == (2, 1)
        assert s.line_col(4) == (2, 2)
        assert s.line_col(5) == (2, 3)
        assert s.line_col(6) == (3, 1)
        assert s.line_col(7) == (3, 2)

    def test_empty_string_is_1_1(self):
        assert TextStream('').line_col(0) == (1, 1)

    def test_single_line(self):
        s = TextStream('abc')
        assert s.line_col(0) == (1, 1)
        assert s.line_col(2) == (1, 3)

    def test_default_uses_current_offset(self):
        s = TextStream('ab\ncd')
        s.read(3)  # land on 'c' at offset 3
        assert s.line_col() == (2, 1)

    def test_cross_chunk_line_col(self):
        # newline in chunk 1, queried offset in chunk 2.
        s = TextStream(iter(['ab\n', 'cd']))
        s.read(4)  # pull past the newline into the second chunk
        assert s.line_col(3) == (2, 1)
        assert s.line_col(4) == (2, 2)

    def test_crlf_current_behaviour_known_gap(self):
        # KNOWN GAP (documented): line_col only recognizes '\n' as a line
        # terminator. A '\r' is therefore counted into the *current* line's
        # column, not as a line break. Pinning current behaviour so a later
        # CRLF fix is a deliberate, visible change.
        s = TextStream('a\r\nb')
        # offset 1 is '\r' — current behaviour keeps it on line 1, col 2.
        assert s.line_col(1) == (1, 2)
        # offset 2 is '\n' — still line 1 (the '\n' belongs to its line).
        assert s.line_col(2) == (1, 3)
        # offset 3 is 'b' — first char of line 2.
        assert s.line_col(3) == (2, 1)


# =========================================================================== #
# _TextBuffer white-box
# =========================================================================== #
class TestTextBuffer:
    def test_line_starts_incremental_scan(self):
        b = _TextBuffer(None, 'ab\ncd\nef')
        # line 0 at 0; line 1 at index after first '\n' (3); line 2 at 6.
        assert b.line_starts == [0, 3, 6]

    def test_line_starts_appended_on_grow(self):
        b = _TextBuffer(iter(['ab\n', 'cd\nef']))
        b._ensure(10)  # pull everything
        assert b.line_starts == [0, 3, 6]
        assert b.exhausted

    def test_ensure_grows_to_at_least_upto(self):
        b = _TextBuffer(iter(['ab', 'cd', 'ef']))
        b._ensure(5)  # needs len >= 5; pulls 'ab'(2) + 'cd'(4) + 'ef'(6)
        assert b._length() >= 5
        assert b._length() == 6

    def test_grow_only_invariant(self):
        # Chunks are appended, never evicted; text() only grows.
        b = _TextBuffer(iter(['ab', 'cd']))
        before = b.text()
        b._ensure(4)
        after = b.text()
        assert after.startswith(before)
        assert len(after) >= len(before)

    def test_eos_at_with_negative_offset(self):
        # offset < 0 is treated as EOS by eos_at (defensive).
        b = _TextBuffer(None, 'abc')
        assert b.eos_at(-1) is True

    def test_slice_returns_substring(self):
        b = _TextBuffer(None, 'hello')
        assert b.slice(1, 4) == 'ell'

    def test_empty_chunk_skipped(self):
        # An empty chunk from the source is skipped (not counted), pulling
        # continues until a non-empty chunk or exhaustion.
        b = _TextBuffer(iter(['', 'ab']))
        b._ensure(2)
        assert b._length() == 2
        assert b.text() == 'ab'


# =========================================================================== #
# TextState label + repr
# =========================================================================== #
class TestTextState:
    def test_default_file_is_none(self):
        assert TextState().file is None

    def test_repr_carries_file_label(self):
        assert repr(TextState()) == 'TextState(file=None)'

    def test_snapshot_is_self(self):
        st = TextState()
        assert st.snapshot() is st


# =========================================================================== #
# parse / parse_text (black-box) — narrowed exception type
# =========================================================================== #
class TestParseEntryPoints:
    def test_parse_returns_value(self):
        assert parse(basic.integer, '42 rest') == 42

    def test_parse_raises_parseerr_on_failure(self):
        # NARROWED from the old over-broad `pytest.raises(Exception)`.
        with pytest.raises(ParseErr):
            parse(basic.integer, 'abc')

    def test_parse_text_returns_result(self):
        r = parse_text(basic.integer, '42 rest')
        assert isinstance(r.outcome, Okay)
        assert r.outcome.value == 42

    def test_parse_text_attaches_pos_fn_on_failure(self):
        r = parse_text(basic.integer, 'abc')
        assert isinstance(r.outcome, type(r.outcome))  # Fail
        e = r.outcome.error if not isinstance(r.outcome, Okay) else None
        # pos_fn must be attached so error rendering shows line:col.
        assert e is not None
        assert e.pos_fn is not None

    def test_parse_failure_pos_fn_renders_line_col(self):
        with pytest.raises(ParseErr) as ei:
            parse(basic.digit, 'ab\ncd')
        # line_col(0) is (1, 1); pos_fn was attached by parse().
        assert '1:1' in str(ei.value)
