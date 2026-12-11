from tpy import dispatch


@dispatch
def g(x: str) -> int:
    return 1


def one() -> int:
    return 1
