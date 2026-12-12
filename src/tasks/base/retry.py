"""How a background job that calls an outside service retries: a few attempts, each waiting longer."""
from dataclasses import dataclass


@dataclass(frozen=True)
class RetryPolicy:
    """
    Attempt ``n`` that failed waits ``n x defer_seconds`` before the next one; after ``max_attempts`` the job
    gives up (it does not use the worker's max_tries).
    """

    max_attempts: int
    defer_seconds: int

    def defer_after(self, attempt: int) -> int | None:
        """Seconds to wait after failed attempt ``attempt`` (arq's ``job_try``); None: that was the last one."""
        if attempt >= self.max_attempts:
            return None
        return attempt * self.defer_seconds
