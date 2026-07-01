from abc import ABC, abstractmethod
from dataclasses import dataclass


class IState[I](ABC):
    @abstractmethod
    def update(self, value: I) -> 'IState[I]':
        raise NotImplementedError

    @abstractmethod
    def format(self) -> str:
        raise NotImplementedError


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
    stream: IStream[I]
    state: IState[I]

    def backtrack(self, consumed: int, state: IState[I]):
        return Context(self.stream.move(-consumed), state)

    def update(self, value: I):
        return Context(self.stream, self.state.update(value))

    def checkpoint(self):
        """Snapshot the current stream offset and state for a later :meth:`restore`.

        Used by the backtracking choice combinators (``|`` on a failed branch,
        ``~`` always). Iterative repetition combinators also rely on it to
        discard a just-failed attempt without re-parsing.
        """
        return (self.stream.tell(), self.state)

    def restore(self, token):
        """Restore this context to a previously captured :meth:`checkpoint`.

        Returns the (possibly new) context at the snapshot offset/state so
        callers can write ``ctx = ctx.restore(tok)`` uniformly across the
        immutable and mutable context models.
        """
        offset, state = token
        return Context(self.stream.seek(offset), state)
