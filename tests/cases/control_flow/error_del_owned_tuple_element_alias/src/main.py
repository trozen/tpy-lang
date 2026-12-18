# `del` of an owned tuple some name still reads an element of is refused:
# destroying the tuple would destroy the element that name refers to (the
# list / field owner twin is silent: BUGS.md#del-container-owner-under-element-alias).
class Box:
    def __init__(self, v: int) -> None:
        self.v = v


def unpack_alias() -> None:
    t = (Box(3), 1)
    a, n = t
    del t  # tpyc: error(/not yet supported/)
    print("unpack_alias", a.v, n)


def main() -> None:
    unpack_alias()


main()
