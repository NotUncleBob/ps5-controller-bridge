"""Shared error type for the AVA1 client.

Preserves the exception contract used by ha-ps5upload's AVA1 modules.
"""


class EngineError(Exception):
    """Console helper unavailable or operation refused."""
