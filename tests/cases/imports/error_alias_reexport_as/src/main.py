# An alias is imported only from the module that declares it
# (BUGS.md#alias-reexport-not-found): an `as` import through a module that
# itself imported it is refused.
from relay import Circle, Shape as S  # tpyc: error(/'Shape' not found in module 'relay'/)


def grow(s: S) -> None:
    if isinstance(s, Circle):
        s.r += 1


def main() -> None:
    c = Circle(1)
    grow(c)
    print(c.r)


main()
