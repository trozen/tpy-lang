# An import cycle through private modules is checked as one through public
# modules: a class with a `list` of a peer module's class is refused there too
# (BUGS.md#cycle-gate-container-field-overreject).
from pkg import _b, _a


def main() -> None:
    print(_a.use(_b.Y()))


main()
