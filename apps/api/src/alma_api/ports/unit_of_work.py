"""A transaction, described structurally.

Decision 0011 puts transaction boundaries explicitly in the hands of whichever
layer opens them (no ORM unit-of-work to do it implicitly). Repository methods
need *some* type for "the transaction I am running in", and this is it — a
Protocol capturing only the four asyncpg.Connection methods repositories
actually call. Structural typing means asyncpg.Connection satisfies it without
this file ever importing asyncpg, which is what keeps `ports/` passing the
architecture test in test_architecture.py.
"""

from __future__ import annotations

from contextlib import AbstractAsyncContextManager
from typing import Any, Protocol


class Transaction(Protocol):
    async def execute(self, query: str, *args: Any) -> str: ...
    async def fetch(self, query: str, *args: Any) -> list[Any]: ...
    async def fetchrow(self, query: str, *args: Any) -> Any | None: ...
    async def fetchval(self, query: str, *args: Any) -> Any: ...


class UnitOfWork(Protocol):
    def transaction(self) -> AbstractAsyncContextManager[Transaction]:
        """Open one transaction. Every repository call made with the yielded
        `Transaction` commits or rolls back together.
        """
        ...
