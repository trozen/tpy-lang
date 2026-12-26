from zstar import TimeoutError

__all__ = ["TimeoutError"]
import aread  # noqa: E402


def bump(t: TimeoutError) -> None:
    t.v += 10
    aread.bump(t)
