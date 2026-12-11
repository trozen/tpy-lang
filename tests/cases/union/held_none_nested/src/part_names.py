from tpy import int32, readonly


class R:
    # A user member named as a runtime helper is not taken for a variant.
    class base_variant:
        pass


type RTree = None | R | list[RTree]
# A type parameter spelled as a generated template parameter.
type Tree[_TpyW] = _TpyW | list[Tree[_TpyW]]
# A type parameter spelled as the runtime `opt_has_value`'s parameter.
type XTree[x] = None | x | list[XTree[x]]


def value_is_none(v: readonly[R]) -> bool:
    # A user function named as the runtime's held-None helper is not called
    # by it.
    return True


def none_x(v: XTree[R] | None) -> bool:
    return v is None


def none_r(x: RTree | None) -> bool:
    return x is None


def none_t(x: Tree[str] | None) -> bool:
    return x is None


def names_main() -> None:
    r: RTree = []
    t: Tree[str] = "leaf"
    x: XTree[R] = R()
    print("names", none_r(r), none_t(t), none_x(x), value_is_none(R()))
