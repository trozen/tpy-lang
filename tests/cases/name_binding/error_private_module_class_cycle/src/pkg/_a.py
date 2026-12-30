from . import _b


class X:
    def tag(self) -> str:
        return "x"


def use(y: "_b.Y") -> str:
    return y.tag()
