"""Protocols the services depend on, and that `infra` implements.

Every port ships three things: the Protocol, a real adapter, and an in-memory
fake — plus one contract suite run against both, so the fake cannot quietly
drift into a lie (decision 0002).
"""
