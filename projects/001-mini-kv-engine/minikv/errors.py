"""Exception types for the MiniKV storage engine."""


class MiniKVError(Exception):
    """Base error for all storage engine failures."""


class CorruptRecordError(MiniKVError):
    """Raised when a non-trailing WAL record fails framing or CRC validation."""


class EngineClosedError(MiniKVError):
    """Raised when operations are attempted on a closed MiniKV instance."""


class KeyNotFoundError(MiniKVError, KeyError):
    """Raised when a required key is missing or expired."""
