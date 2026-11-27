class ImageProbeError(RuntimeError):
    """Raised when landed bytes are not a usable image. Message is the quarantine reason."""


class AudioProbeError(RuntimeError):
    """Raised when landed bytes are not playable audio. Message is the quarantine reason."""


class ObjectTooLargeError(RuntimeError):
    """Raised when a landed object exceeds its configured byte limit."""


class ObjectMissingError(RuntimeError):
    """Raised when a landing key named in a commit does not exist on the object store."""


class ObjectIntegrityError(RuntimeError):
    """Raised when object bytes do not match the immutable metadata stored in the database."""


class CursorValidationError(ValueError):
    """Raised when a search cursor cannot be decoded or validated."""


class ConflictError(RuntimeError):
    """Raised when a request collides with state that already exists."""


class NotFoundError(RuntimeError):
    """Raised when a requested record does not exist."""


class ActivityUnavailableError(RuntimeError):
    """Raised when the ClickHouse event store cannot answer an activity query."""


class TooManyUploadsError(RuntimeError):
    """Raised when MAX_CONCURRENT_UPLOADS is already reached server-wide."""


class AnnotationValidationError(ValueError):
    """Raised when an annotation schema or JSONL artifact is invalid."""


class AnnotationPreviewError(ValueError):
    """Raised when a stored annotation cannot be normalized for preview."""


class MembersTooLargeError(Exception):
    """Partition member của một version vượt trần nạp vào RAM.

    Tách khỏi ObjectTooLargeError: cái kia nói về MỘT object trên S3, cái này
    nói về tổng số dòng của một partition Iceberg trải trên nhiều file.
    """
