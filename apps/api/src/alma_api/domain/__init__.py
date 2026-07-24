"""Entities, value objects and business rules.

This package must import no framework and no driver — no FastAPI, no asyncpg.
That constraint is what lets the whole unit suite run in under two seconds with
no I/O, which is what makes TDD viable here rather than aspirational
(decision 0002). CI enforces it with an import rule.
"""
