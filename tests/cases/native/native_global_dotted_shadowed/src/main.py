# A parameter or local named like an imported module shadows it, so
# `ex.native_global(...)` on it is an ordinary method call whose value fills
# the `_`, not a native global.
import tpy.extern as ex


class Maker:
    def native_global(self, v: str) -> float:
        return 7.5


def from_param(ex: Maker) -> float:
    result: _ = ex.native_global("x")  # tpyc: ok
    return result


def from_local() -> float:
    ex = Maker()
    result: _ = ex.native_global("y")  # tpyc: ok
    return result


def main() -> None:
    print("param:", from_param(Maker()))
    print("local:", from_local())


main()
