from tpy import dispatch


@dispatch
def g(x: str) -> int:
    return 1


def v() -> int:
    return 1
