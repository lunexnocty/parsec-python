"""Unit tests for the refactored streaming :class:`TextStream`.

Phase 2 reworked the internal text stream into a *mutable offset* view over a
*lazy, grow-only, chunked* buffer (:class:`_TextBuffer`) with an incremental
``line_starts`` cache backing :meth:`line_col`. These tests pin down:

* the public ``read``/``peek``/``tell``/``eos``/``seek``/``move`` contract that
  :mod:`parsec.core` and :mod:`parsec.context` depend on (unchanged shapes);
* laziness — the chunk source is only pulled as far as the parser actually
  reads (so a long/infinite stream is never fully loaded up front);
* buffer retention across backtracking (``move``/``seek`` to an earlier
  offset still sees the already-read data, because the buffer is grow-only);
* the 1-based ``line_col`` convention, including across chunk boundaries.

These tests import :class:`TextStream` directly from
``parsec.text.context`` and exercise it in isolation; the high-level
``parse_text`` smoke test at the bottom guards against a regression that
breaks the rest of the stack.
"""

import io

from parsec.context import Context
from parsec.core import Okay
from parsec.text import basic, parse_text
from parsec.text.context import TextState, TextStream


# --------------------------------------------------------------------------- #
# str source basics
# --------------------------------------------------------------------------- #
def test_str_read_advances_peek_does_not():
    s = TextStream('hello')
    assert s.tell() == 0
    assert s.peek() == ['h']
    assert s.tell() == 0  # peek does not advance
    assert s.read() == ['h']
    assert s.tell() == 1
    assert s.peek() == ['e']
    assert s.read() == ['e']
    assert s.tell() == 2


def test_str_read_n_returns_list():
    s = TextStream('hello')
    assert s.read(3) == ['h', 'e', 'l']
    assert s.tell() == 3
    assert s.peek(2) == ['l', 'o']


def test_str_eos_mid_and_end():
    s = TextStream('hi')
    assert s.eos() is False
    s.read()  # 'h'
    assert s.eos() is False
    s.read()  # 'i'
    assert s.eos() is True
    # one more read returns an empty list, never raises (EOS contract)
    assert s.read() == []
    assert s.eos() is True


def test_str_read_past_eos_is_short_not_error():
    s = TextStream('ab')
    assert s.read(10) == ['a', 'b']
    assert s.tell() == 2
    assert s.peek(10) == []


# --------------------------------------------------------------------------- #
# rewind across reads (buffer retention)
# --------------------------------------------------------------------------- #
def test_rewind_via_move_sees_retained_data():
    s = TextStream('hello')
    assert s.read(3) == ['h', 'e', 'l']
    assert s.tell() == 3
    back = s.move(-3)
    assert back.tell() == 0
    # the data read earlier is still present in the shared buffer
    assert back.read(3) == ['h', 'e', 'l']


def test_rewind_via_seek_to_earlier_offset():
    s = TextStream('hello')
    assert s.read(4) == ['h', 'e', 'l', 'l']
    start = s.seek(0)
    assert start.tell() == 0
    assert start.read(2) == ['h', 'e']
    # seek to an arbitrary earlier offset also works
    mid = s.seek(2)
    assert mid.read(2) == ['l', 'l']


def test_seek_and_move_share_buffer_with_original():
    s = TextStream('hello')
    s.read(3)  # buffer now holds 'hel'
    view = s.seek(1)
    assert view.read(2) == ['e', 'l']
    # original's offset is independent (mutable offset, shared buffer)
    assert s.tell() == 3


# --------------------------------------------------------------------------- #
# streaming across chunk boundaries
# --------------------------------------------------------------------------- #
def test_streaming_across_chunk_boundary():
    s = TextStream(iter(['ab', 'cd', 'ef']))
    seen: list[str] = []
    while not s.eos():
        seen.append(s.read()[0])
    assert seen == ['a', 'b', 'c', 'd', 'e', 'f']
    assert s.eos() is True
    # char-by-char across the b->c boundary is the load-bearing case
    s2 = TextStream(iter(['ab', 'cd', 'ef']))
    assert s2.read() == ['a']
    assert s2.read() == ['b']  # end of first chunk
    assert s2.read() == ['c']  # start of second chunk — pulls lazily
    assert s2.eos() is False


def test_eos_is_false_until_after_last_char():
    s = TextStream(iter(['ab', 'cd']))
    s.read(3)  # 'a','b','c' — second chunk pulled, one char ('d') remains
    assert s.eos() is False
    s.read()  # 'd'
    assert s.eos() is True


# --------------------------------------------------------------------------- #
# laziness — the source is not pre-consumed
# --------------------------------------------------------------------------- #
def test_lazy_pulling_only_first_chunk_read():
    pulled: list[str] = []

    def gen():
        for ch in ('x', 'y', 'z'):
            pulled.append(ch)
            yield ch

    s = TextStream(gen())
    # Read exactly one char from the first chunk and stop.
    assert s.read() == ['x']
    assert pulled == ['x']  # only the first chunk was pulled; 'y','z' not consumed


def test_lazy_pulling_grows_as_needed():
    pulled: list[str] = []

    def gen():
        for ch in ('xy', 'zw'):
            pulled.append(ch)
            yield ch

    s = TextStream(gen())
    assert s.read() == ['x']
    assert pulled == ['xy']  # one full chunk for the single char
    assert s.read() == ['y']  # still inside first chunk, no new pull
    assert pulled == ['xy']
    assert s.read() == ['z']  # crosses into second chunk
    assert pulled == ['xy', 'zw']


# --------------------------------------------------------------------------- #
# file-like source
# --------------------------------------------------------------------------- #
def test_filelike_source():
    s = TextStream(io.StringIO('abc123'))
    assert s.read(3) == ['a', 'b', 'c']
    assert s.peek(3) == ['1', '2', '3']
    assert s.read(3) == ['1', '2', '3']
    assert s.eos() is True


def test_filelike_source_larger_than_chunk():
    # _FILE_CHUNK_SIZE is 4096; exercise a multi-block read.
    payload = 'A' * 10_000
    s = TextStream(io.StringIO(payload))
    chunk = s.read(10_000)
    assert len(chunk) == 10_000
    assert all(c == 'A' for c in chunk)
    assert s.eos() is True


# --------------------------------------------------------------------------- #
# line_col correctness (1-based, matches TextState)
# --------------------------------------------------------------------------- #
def test_line_col_three_lines():
    # offsets: 0='a' 1='b' 2='\n' 3='c' 4='d' 5='\n' 6='e' 7='f'
    s = TextStream('ab\ncd\nef')
    assert s.line_col(0) == (1, 1)  # 'a'
    assert s.line_col(1) == (1, 2)  # 'b'
    assert s.line_col(2) == (1, 3)  # '\n' belongs to line 1
    assert s.line_col(3) == (2, 1)  # 'c'
    assert s.line_col(4) == (2, 2)  # 'd'
    assert s.line_col(5) == (2, 3)  # '\n' belongs to line 2
    assert s.line_col(6) == (3, 1)  # 'e'
    assert s.line_col(7) == (3, 2)  # 'f'


def test_line_col_default_uses_current_offset():
    s = TextStream('ab\ncd')
    s.read(3)  # land on 'c' at offset 3
    assert s.line_col() == (2, 1)


def test_line_col_empty_and_single_line():
    s0 = TextStream('')
    assert s0.line_col(0) == (1, 1)  # degenerate: no chars, still (1,1)
    s1 = TextStream('abc')
    assert s1.line_col(0) == (1, 1)
    assert s1.line_col(2) == (1, 3)


def test_line_col_streaming_across_chunks():
    # newline lives in the first chunk, the queried offset in the second.
    s = TextStream(iter(['ab\n', 'cd']))
    s.read(4)  # pull past the newline into the second chunk
    assert s.line_col(3) == (2, 1)  # 'c' starts line 2
    assert s.line_col(4) == (2, 2)  # 'd'


# --------------------------------------------------------------------------- #
# integration smoke — the stream change must not regress the public API
# --------------------------------------------------------------------------- #
def test_parse_text_identifier_smoke():
    result = parse_text(basic.identifier, 'abc_123 rest')
    assert isinstance(result.outcome, Okay)
    assert result.outcome.value == 'abc_123'
    assert result.consumed == 7


def test_parse_text_digit_many_smoke():
    result = parse_text(basic.digit.many(), '123abc')
    assert isinstance(result.outcome, Okay)
    assert result.outcome.value == ['1', '2', '3']
    assert result.consumed == 3


# --------------------------------------------------------------------------- #
# backtracking across a chunk boundary (the riskiest stream<->combinator
# interaction): a `|` branch fails after consuming across two chunks, and the
# alternative must re-read that same input from the shared grow-only buffer.
# --------------------------------------------------------------------------- #
def _one_char_chunks(text):
    for ch in text:
        yield ch


def test_backtrack_across_chunk_boundary():
    # First branch consumes 'a','c' then fails on 'c' != 'b'; `|` backtracks
    # across the 1-char chunk boundary and the second branch succeeds on 'ac'.
    p = basic.literal('ab') | basic.literal('ac')
    ctx = Context(TextStream(_one_char_chunks('ac')), TextState())
    r = p.run(ctx)
    assert isinstance(r.outcome, Okay)
    assert r.outcome.value == 'ac'
    assert r.consumed == 2


def test_streaming_matches_str_for_nested_json():
    # A nesting/array-heavy doc must parse identically whether fed as one str
    # or as 1-char chunks (guards streaming + recursive `define` + `sep_by`).
    import examples.json as J

    doc = '{"a":[1,2,3],"b":{"c":true,"d":null},"f":3.14}'

    expected_r = parse_text(J.jsonValue, doc)
    assert isinstance(expected_r.outcome, Okay)
    expected = expected_r.outcome.value

    ctx = Context(TextStream(_one_char_chunks(doc)), TextState())
    r = J.jsonValue.run(ctx)
    assert isinstance(r.outcome, Okay)
    assert _builtin(r.outcome.value) == _builtin(expected)


def _builtin(v):
    from examples.json import JsonObject, JsonArray, JsonString, JsonNumber, JsonBool, JsonNull

    if isinstance(v, JsonObject):
        return {k: _builtin(x) for k, x in v.value.items()}
    if isinstance(v, JsonArray):
        return [_builtin(x) for x in v.value]
    if isinstance(v, (JsonString, JsonNumber, JsonBool)):
        return v.value
    if isinstance(v, JsonNull):
        return None
    return v
