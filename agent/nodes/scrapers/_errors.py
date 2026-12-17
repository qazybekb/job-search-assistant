"""Shared error types for board scrapers."""


class BoardError(Exception):
    """Raised when a job board's listing cannot be fetched or parsed.

    A broken board is not an empty one: scrapers raise this instead of
    returning ([], []), so callers can tell the two apart and log it.
    """


class PartialBoard(BoardError):
    """Raised when the board was only partly read.

    Carries the jobs read before the failure (and, once classified, the
    relevant and rejected lists) so callers can keep them while recording
    the board as partial instead of OK.
    """

    def __init__(self, message, *, jobs=None, relevant=None, rejected=None):
        super().__init__(message)
        self.jobs = list(jobs or [])
        self.relevant = list(relevant or [])
        self.rejected = list(rejected or [])
