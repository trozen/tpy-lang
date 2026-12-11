from tpy import int32


class C:
    def __init__(self) -> None:
        pass

    def v(self) -> int:
        return 1


class S:
    def __init__(self) -> None:
        pass

    def v(self) -> int:
        return 1


def f() -> int:
    return 1


def v() -> int:
    return 1


type T = int32
