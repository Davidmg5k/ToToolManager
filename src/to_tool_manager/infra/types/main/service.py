"""Include / Exclude wrappers for method-name filters.

``Include`` and ``Exclude`` are small argument markers accepted anywhere a
``MethodsType`` (a frozenset of method names) is accepted. They make the
intent of a filter explicit::

    ToolMiddleware(include=Include(["create", "list"]))
    ToolMiddleware(exclude=Exclude(["delete"]))
"""

from __future__ import annotations

from collections.abc import Iterator, Sequence
from dataclasses import dataclass


@dataclass(frozen=True, slots=True)
class Include:
    """Wrapper to include specific method names.

    Precondition: ``include`` is a sequence of method names.
    Postcondition: stores the sequence and behaves as an iterable of names.
    """

    include: Sequence[str]

    def __iter__(self) -> Iterator[str]:
        return iter(self.include)

    def __len__(self) -> int:
        return len(self.include)


@dataclass(frozen=True, slots=True)
class Exclude:
    """Wrapper to exclude specific method names.

    Precondition: ``exclude`` is a sequence of method names.
    Postcondition: stores the sequence and behaves as an iterable of names.
    """

    exclude: Sequence[str]

    def __iter__(self) -> Iterator[str]:
        return iter(self.exclude)

    def __len__(self) -> int:
        return len(self.exclude)
