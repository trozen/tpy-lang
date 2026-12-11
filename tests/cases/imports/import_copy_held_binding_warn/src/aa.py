# `aa`'s `__all__` lists `extra` when `ab` star-imports it, and leaves it out
# once `aa` finishes.
__all__ = ["base", "extra"]


def base() -> int:
    return 3


def extra() -> int:
    return 4


import ab  # noqa: E402
__all__ = ["base"]
