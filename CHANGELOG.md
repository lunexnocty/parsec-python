# Changelog

## [Unreleased] — high-performance refactor

A from-scratch rework of the engine for speed and long-stream support, on branch
`refactor/high-perf`. The public combinator API (`Parser` methods, `|` / `/` /
`&` / `>>` / `@` / `~` operators, `parsec.combinator`, `parsec.text`) is
unchanged; the changes below are to the lower-level `Context` / `Result` /
stream / error types.

### Performance & capacity
- **Iterative repetition/chaining.** `some` / `many` / `repeat` / `sep_by` /
  `end_by` / `many_till` / `chainl1` / `chainr1` / `chainl` / `chainr` / `tokens`
  no longer recurse once per matched element — they loop. Flat sequences of any
  length (long numbers, big arrays, long operator chains) parse without hitting
  `RecursionError`. (Grammar *nesting* depth is still bounded by the Python
  recursion limit, as for any recursive-descent parser.)
- **Mutable, single-object `Context`.** One `Context` is threaded through a
  whole parse and mutated in place; combinators no longer allocate a new
  `Context` per step. Backtracking uses an explicit `checkpoint()` / `restore()`
  pair (offset + user-state snapshot).
- **Deferred position tracking.** Line/column are no longer recomputed per
  consumed token. Position is derived on demand from the stream offset via an
  incremental line-start cache (`TextStream.line_col`), O(log n) after a
  one-time scan.
- **Streaming, chunked input.** `TextStream` now accepts a `str`, an iterable of
  `str` chunks, or a file-like object, and only pulls as much input as the
  parser actually reads (grow-only buffer). Long/large sources need not be
  loaded into memory up front.

### Errors
- Error nodes now carry the stream **offset** and a **user-state snapshot** at
  the failure point, in addition to their value/tree. `line:col` is resolved
  lazily at render time (`pretty(pos_fn)`), so merged `AlterError` trees report
  correct positions.
- `__eq__` / `__hash__` compare `value` + `offset` and deliberately ignore the
  render-only user-state snapshot, so `Expected.resolve()` deduplication still
  works.
- The tree structure (`Expected` / `AlterError` with `join()` / `resolve()`) is
  preserved.

### Breaking changes (low-level types)
- `Result` is now `{outcome, consumed}` — the `context` field is gone. The
  context is the single mutable `Context` owned by the caller / `parse()`.
- `Context` is mutable: it has `checkpoint()` / `restore(token)` and no longer
  has `backtrack()` or `update()`. `restore()` rewinds both the stream offset
  and the user state, in place.
- `IState` only requires `snapshot()` now; `update()` / `format()` are no
  longer called by the framework. `ValueState` is a base for immutable,
  value-type states (`snapshot` returns `self`, zero-copy).
- `TextState` is a pure user state holding only a `file` label (it no longer
  tracks line/column). Position lives in the stream.
- `UnExpected(value, offset, user_state)` / `EOSError(offset, user_state)` —
  note the new constructor signatures.

### Internal
- Engine helper `_run(ctx, p) -> (outcome, consumed)`; combinators rely on the
  mutable context advancing in place rather than threading `result.context`.
- CI runs `pytest` (it previously ran `unittest discover`, which collected
  **0** tests because the test classes did not subclass `TestCase`).

### Tests
- **Test suite rebuilt along the source layout (1:1).** Each `parsec/**.py`
  module now has a matching `tests/test_*.py`; the old `tests/parser/` tree
  (6 files) is gone. 334 tests, 96% line coverage (`--cov=parsec`).
- **Black-box / white-box split per module.** Black-box cases parse through
  `parse()` / `parse_text()` and assert user-visible outcomes (values,
  success/failure, trailing-operator preservation); white-box sections pin
  `Result.consumed`, error-tree structure, checkpoint/restore, and the
  `RuntimeError` guards in the iterative combinators.
- **Property-based tests (hypothesis)** for the monad laws (left/right
  identity, associativity) and functor laws (identity, composition). `hypothesis`
  and `pytest-cov` are now dev dependencies.
- **De-duplication.** The old `test_long_input.py`'s 6 overlapping recursion
  regressions collapsed into a single parametrized case; `consumed`
  assertions live in one white-box section per combinator instead of being
  scattered; `test_combinator.py` only verifies curried-wrapper delegation
  (semantics are tested once in `test_core.py`).
- **Hardened assertions.** Structured checks (child counts, exact offsets,
  exact types) replace the old substring-matching weak assertions in
  `test_error`. `parse()` failure is now narrowed to `ParseErr` (was an
  over-broad `Exception`).
- **Known-wart pinning.** The non-atomic `where` / `eq` / `char` filter
  primitives (consume-then-test → mismatch reports `consumed == 1`) and the
  CRLF `line_col` gap are pinned in dedicated white-box sections with
  "known gap" notes, so a later fix is a deliberate, visible change.
- No test depends on `examples.*` (the streaming-equivalence property is
  tested as a pure stream property across the four legal source shapes).
