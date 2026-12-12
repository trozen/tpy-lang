# A generic function a resolver operand calls through its module.
from tpy import Own


def make_empty[T]() -> Own[list[T]]:
    return []
