"""Use cases. Depends on `domain` and `ports` only, never on `infra`.

Services own transaction boundaries explicitly — there is no ORM unit of work to
do it for us (decision 0011).
"""
