from astar import TimeoutError

__all__ = ["TimeoutError"]
import zread  # noqa: E402


def bump(t: TimeoutError) -> None:
    t.v += 10
    zread.bump(t)
