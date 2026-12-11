# An alias is imported only from the module that declares it
# (BUGS.md#alias-reexport-not-found): `relay.Shape` through a module that
# itself imported it names no alias, so the call refuses the argument.
import relay
from q import Circle


def grow(s: relay.Shape) -> None:
    if isinstance(s, Circle):
        s.r += 1


def main() -> None:
    c = Circle(1)
    grow(c)  # tpyc: error(/Type mismatch in argument 's'/)
    print(c.r)


main()
