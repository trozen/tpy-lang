from tpy import dispatch


@dispatch
def show(x: str) -> None:
    print("str", x)


@dispatch
def show(x: bool) -> None:
    print("bool", x)


def plain(x: bool) -> None:
    print("plain", x)
