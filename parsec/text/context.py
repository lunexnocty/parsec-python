from bisect import bisect_right
from typing import IO, Iterable, Iterator, cast

from parsec.context import Context as _Context
from parsec.context import IStream as _IStream
from parsec.context import ValueState as _ValueState
from parsec.core import Fail as _Fail
from parsec.core import Okay as _Okay
from parsec.core import Parser as _Parser
from parsec.core import Result as _Result

#: Read size used when pulling from a file-like source. Tuned to the common
#: OS page / block size so streaming a real file issues a bounded number of
#: reasonably sized reads rather than one giant slurp.
_FILE_CHUNK_SIZE = 4096


class _TextBuffer:
    """Grow-only backing store for one or more :class:`TextStream` views.

    Holds the accumulated text, the (possibly lazy) chunk source, an
    ``exhausted`` flag, and a monotonic ``line_starts`` cache. Because the
    buffer only ever grows — chunks are appended, never edited or evicted —
    the line-start cache never needs invalidation: each newly appended chunk
    is scanned once for ``'\\n'`` and the offsets of any new line starts are
    appended.

    All views created via :meth:`TextStream.seek` / :meth:`TextStream.move`
    share a single ``_TextBuffer``, so a backtracked view sees everything an
    earlier view read, and the line-start cache is paid for once and reused.
    """

    __slots__ = ('_buf', '_source', 'exhausted', 'line_starts')

    def __init__(self, source: Iterable[str] | None, text: str = '') -> None:
        self._buf: list[str] = [text]
        self._source: Iterator[str] | None = None if source is None else iter(source)
        self.exhausted: bool = source is None
        # ``line_starts[i]`` is the absolute offset at which line ``i`` (0-based)
        # begins. Line 0 always starts at offset 0; new line starts (the index
        # *after* a ``'\n'``) are appended lazily as data lands.
        self.line_starts: list[int] = [0]
        if text:
            self.line_starts.extend(self._scan(text, 0))

    @staticmethod
    def _scan(text: str, base: int) -> list[int]:
        """Absolute offsets of every ``'\\n'``-initiated line start in ``text``,
        where each new line begins at the index *after* a ``'\\n'``."""
        starts: list[int] = []
        idx = text.find('\n')
        while idx != -1:
            starts.append(base + idx + 1)
            idx = text.find('\n', idx + 1)
        return starts

    def _ensure(self, upto: int) -> None:
        """Pull source chunks until ``len(buffer) >= upto`` or the source is
        exhausted, scanning each freshly appended chunk for new line starts."""
        if self.exhausted:
            return
        while self._length() < upto:
            chunk = self._next_chunk()
            if chunk is None:
                self.exhausted = True
                self._source = None
                return
            if not chunk:
                continue
            base = self._length()
            self._buf.append(chunk)
            self.line_starts.extend(self._scan(chunk, base))

    def _next_chunk(self) -> str | None:
        """Advance the source iterator by one element. Returns the chunk
        (possibly empty) or ``None`` when the source is exhausted."""
        assert self._source is not None
        try:
            return next(self._source)
        except StopIteration:
            return None

    def _length(self) -> int:
        return sum(len(c) for c in self._buf)

    def text(self) -> str:
        """Materialize the full buffered text. Mainly for debugging/tests."""
        return ''.join(self._buf)

    def slice(self, start: int, end: int) -> str:
        """Return ``buffer[start:end]`` after ensuring enough is buffered."""
        self._ensure(end)
        # Slicing is the common case and building the joined string per call is
        # acceptable in v1; the buffer is grow-only and bounded by what has been
        # read so far, not the whole input.
        return self.text()[start:end]

    def eos_at(self, offset: int) -> bool:
        """True when no input exists at ``offset`` (pulls the source first)."""
        self._ensure(offset + 1)
        return offset < 0 or offset >= self._length()

    def line_col(self, offset: int) -> tuple[int, int]:
        """1-based ``(line, col)`` of ``offset``.

        ``line = line_index + 1`` and ``col = offset - line_starts[line_index] + 1``
        where ``line_index = bisect_right(line_starts, offset) - 1``. The char
        at offset 0 is line 1, col 1 (matching :class:`TextState`). The returned
        position is undefined for ``offset`` past the buffered end; callers
        should ensure (or accept) that ``offset`` lies within read data.
        """
        self._ensure(offset + 1)
        line_index = bisect_right(self.line_starts, offset) - 1
        if line_index < 0:
            line_index = 0
        return (line_index + 1, offset - self.line_starts[line_index] + 1)


class TextStream(_IStream[str]):
    """A text input view over a shared, grow-only :class:`_TextBuffer`.

    The first constructor argument (``source``) may be:

    * a ``str`` — the whole text is available immediately (single chunk).
    * an ``Iterable[str]`` — chunks are pulled lazily as they are needed.
    * a file-like object (anything with a ``.read`` method) — read in
      :data:`_FILE_CHUNK_SIZE` blocks lazily.

    Each instance carries its own mutable ``_offset``; :meth:`seek` /
    :meth:`move` return a *new* :class:`TextStream` that reuses the same
    underlying buffer (and its line-start cache), so backtracking to an
    earlier offset always finds the data still present.
    """

    def __init__(
        self,
        source: str | Iterable[str] | IO[str] | None,
        offset: int = 0,
        *,
        _buffer: _TextBuffer | None = None,
    ) -> None:
        if _buffer is not None:
            # Internal path: share an existing buffer (used by seek/move).
            self._buffer = _buffer
        elif source is None:
            # ``source`` is only ``None`` on the internal seek/move path, which
            # always supplies ``_buffer``; defend against a bare misuse.
            raise TypeError('TextStream requires a source unless _buffer is given')
        elif isinstance(source, str):
            self._buffer = _TextBuffer(None, source)
        elif hasattr(source, 'read'):
            # ``hasattr`` narrows structurally here; cast tells pyright the
            # file-like branch is the only remaining option.
            self._buffer = _TextBuffer(_iter_filelike(cast(IO[str], source)))
        else:
            self._buffer = _TextBuffer(iter(source))
        self._offset = offset

    def read(self, n: int = 1) -> list[str]:
        chars = self._buffer.slice(self._offset, self._offset + n)
        self._offset += len(chars)
        return list(chars)

    def peek(self, n: int = 1) -> list[str]:
        return list(self._buffer.slice(self._offset, self._offset + n))

    def move(self, offset: int) -> 'TextStream':
        return TextStream(None, self._offset + offset, _buffer=self._buffer)

    def seek(self, offset: int) -> 'TextStream':
        return TextStream(None, offset, _buffer=self._buffer)

    def tell(self) -> int:
        return self._offset

    def eos(self) -> bool:
        return self._buffer.eos_at(self._offset)

    def line_col(self, offset: int | None = None) -> tuple[int, int]:
        """1-based ``(line, col)`` at ``offset`` (defaults to the current one)."""
        return self._buffer.line_col(self._offset if offset is None else offset)


def _iter_filelike(filelike: IO[str]) -> Iterable[str]:
    """Yield ``_FILE_CHUNK_SIZE`` blocks from a file-like object until exhausted."""
    read = filelike.read
    while True:
        chunk = read(_FILE_CHUNK_SIZE)
        if not chunk:
            return
        yield chunk


class TextState(_ValueState[str]):
    """Pure user state for text parsing — just a ``file`` label.

    Position (line:col) is no longer tracked here; it is resolved on demand
    from the stream offset via :meth:`TextStream.line_col` (attached to errors
    as ``pos_fn`` at parse time).
    """

    from pathlib import Path

    def __init__(self, file: 'TextState.Path | None' = None):
        self.file = None if file is None else str(file.absolute())

    def __repr__(self):
        return f'TextState(file={self.file!r})'


def parse_text[R](parser: _Parser[str, R], text: str) -> _Result[str, R]:
    """Run ``parser`` on ``text`` and return the full :class:`Result`.

    Unlike :func:`parse`, this does not unwrap the outcome, so callers can
    inspect ``consumed`` and the error tree. Centralizing context construction
    here keeps tests decoupled from the ``Context`` shape.
    """
    stream = TextStream(text)
    ctx = _Context(stream, TextState())
    ret = parser.run(ctx)
    # Attach the stream's line:col resolver so error rendering shows positions
    # even when the caller inspects ``ret.outcome.error`` directly.
    if isinstance(ret.outcome, _Fail):
        ret.outcome.error.pos_fn = stream.line_col
    return ret


def parse[R](parser: _Parser[str, R], text: str):
    stream = TextStream(text)
    ctx = _Context(stream, TextState())
    ret = parser.run(ctx)
    match ret.outcome:
        case _Okay(value=v):
            return v
        case _Fail(error=e):
            e.pos_fn = stream.line_col
            raise e
