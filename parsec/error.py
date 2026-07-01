from abc import ABC, abstractmethod
from itertools import chain
from typing import Callable, Iterable


class ParseErr(Exception, ABC):
    indent = 4
    # Render-only resolver attached by the parse entry points (e.g.
    # ``stream.line_col``); ``pretty`` uses it to turn ``offset`` into line:col.
    # Declared on the base so entry points can set it on any ``ParseErr``.
    pos_fn: Callable[[int], tuple[int, int]] | None = None

    def __str__(self):
        return self.pretty()

    @staticmethod
    def _pos(offset: int, pos_fn: Callable[[int], tuple[int, int]] | None) -> str:
        if pos_fn is None:
            return f'offset {offset}'
        line, col = pos_fn(offset)
        return f'{line}:{col}'

    @abstractmethod
    def pretty(self, pos_fn: Callable[[int], tuple[int, int]] | None = None, indent: int = 0) -> str:
        raise NotImplementedError


class UnExpected(ParseErr):
    def __init__(self, value: str, offset: int, user_state):
        self.value = value
        self.offset = offset
        self.user_state = user_state
        self.pos_fn: Callable[[int], tuple[int, int]] | None = None

    def __hash__(self):
        return hash((type(self), self.value, self.offset))

    def __eq__(self, other: object):
        if other is self:
            return True
        # user_state is a render-only snapshot: two errors equal in value+offset
        # are the same error (so Expected.resolve()'s set() dedup still works).
        return (
            isinstance(other, UnExpected)
            and self.value == other.value
            and self.offset == other.offset
        )

    def pretty(self, pos_fn: Callable[[int], tuple[int, int]] | None = None, indent: int = 0):
        pf = pos_fn if pos_fn is not None else self.pos_fn
        pad = ' ' * indent if indent > 0 else '\n'
        us = '' if self.user_state is None else f' {{state={self.user_state!r}}}'
        return f'{pad}UnExpected {self.value} at {self._pos(self.offset, pf)}{us}'


def EOSError(offset: int, user_state):
    return UnExpected('<EOS>', offset, user_state)


class Expected(ParseErr):
    def __init__(self, value: str, children: Iterable[ParseErr] | None = None):
        self.value = value
        self.children: list[ParseErr] = [] if children is None else list(children)
        self.pos_fn: Callable[[int], tuple[int, int]] | None = None
        self.resolve()

    def __hash__(self):
        return hash((self.value, tuple(self.children)))

    def __eq__(self, other: object):
        if other is self:
            return True
        return isinstance(other, Expected) and self.value == other.value and self.children == other.children

    def resolve(self):
        children = chain.from_iterable(
            child.children if isinstance(child, AlterError) else [child] for child in self.children
        )
        # Dedup — works because UnExpected.__hash__ ignores user_state.
        self.children = list({c for c in children})

    def pretty(self, pos_fn: Callable[[int], tuple[int, int]] | None = None, indent: int = 0):
        pf = pos_fn if pos_fn is not None else self.pos_fn
        pad = ' ' * indent if indent > 0 else '\n'
        msg = [f'{pad}Expected {self.value}']
        for child in self.children:
            msg.append(child.pretty(pf, indent + self.indent))
        return '\n'.join(msg)


class AlterError(ParseErr):
    def __init__(self, children: list[ParseErr] | None = None):
        self.children: list[ParseErr] = children or []
        self.pos_fn: Callable[[int], tuple[int, int]] | None = None

    def __hash__(self):
        return hash(tuple(self.children))

    def __eq__(self, other: object):
        if other is self:
            return True
        return isinstance(other, AlterError) and self.children == other.children

    def join(self):
        children = chain.from_iterable(
            child.children if isinstance(child, AlterError) else [child] for child in self.children
        )
        return AlterError(list(children))

    def pretty(self, pos_fn: Callable[[int], tuple[int, int]] | None = None, indent: int = 0):
        # AlterError has no position of its own, but resolve pos_fn (falling back
        # to the instance's) for API symmetry with the other error classes.
        _ = pos_fn if pos_fn is not None else self.pos_fn
        pad = ' ' * indent if indent > 0 else '\n'
        return f'{pad}AlterError'
