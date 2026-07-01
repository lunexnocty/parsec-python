from abc import ABC, abstractmethod
from dataclasses import dataclass


class IState[I](ABC):
    def update(self, value: I) -> 'IState[I]':
        """No longer called by the framework (kept for backward compat)."""
        raise NotImplementedError

    def format(self) -> str:
        """No longer called by the framework (kept for backward compat)."""
        raise NotImplementedError

    @abstractmethod
    def snapshot(self) -> 'IState[I]':
        """Return a value that :meth:`Context.restore` can reinstate.

        For an immutable value-type state this is just ``self`` (zero cost);
        a mutable state must return an independent copy here.
        """
        raise NotImplementedError


class ValueState[I](IState[I]):
    """Base for immutable, value-type states.

    Because the state is never mutated in place, :meth:`snapshot` is free — it
    returns ``self`` — and :meth:`Context.restore` simply rebinds the context's
    state field back to the captured instance. The framework no longer calls
    ``update``/``format``; a user state only needs ``snapshot`` (plus whatever
    fields the application cares about).
    """

    def snapshot(self) -> 'IState[I]':
        return self


class IStream[I](ABC):
    @abstractmethod
    def tell(self) -> int:
        raise NotImplementedError

    @abstractmethod
    def read(self, n: int = 1) -> list[I]:
        raise NotImplementedError

    @abstractmethod
    def peek(self, n: int = 1) -> list[I]:
        raise NotImplementedError

    @abstractmethod
    def seek(self, offset: int) -> 'IStream[I]':
        raise NotImplementedError

    @abstractmethod
    def move(self, offset: int) -> 'IStream[I]':
        raise NotImplementedError

    @abstractmethod
    def eos(self) -> bool:
        raise NotImplementedError


@dataclass
class Context[I]:
    """The mutable parse state, threaded as a single object through one parse.

    Carries the input ``stream`` and the ``state``. The stream is advanced in
    place by ``item``; the user ``state`` is replaced wholesale by
    :meth:`restore` when a branch is rewound. Position is no longer tracked in
    the state — it lives in the stream offset — so combinators never allocate a
    new ``Context`` per step; the same object flows through the whole parse.
    """

    stream: IStream[I]
    state: IState[I]

    def checkpoint(self):
        """Snapshot ``(stream offset, state)`` for a later :meth:`restore`.

        Used by the backtracking combinators (``|`` on a failed branch, ``~``
        always) and by the iterative repetition combinators to discard a
        just-failed attempt. The offset is captured as a value and the state
        via :meth:`IState.snapshot`, so later in-place mutation cannot corrupt
        the captured point.
        """
        return (self.stream.tell(), self.state.snapshot())

    def restore(self, token) -> 'Context[I]':
        """Restore this context in place to a :meth:`checkpoint` snapshot.

        Returns ``self`` (identity preserved) so callers may write
        ``ctx = ctx.restore(tok)`` uniformly.
        """
        offset, state = token
        self.stream = self.stream.seek(offset)
        self.state = state
        return self
