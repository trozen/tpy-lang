# A type parameter shadows the module's import of its name, also from a
# generator expression inside a nested def, so `Factory()` names the type
# parameter, not the imported Array (CPython: TypeError, a type parameter
# is not callable). The refusal is right; this message is misleading
# (BUGS.md#type-param-not-a-binding).
from tpy import Array, int32
from tpy import Array as Factory


def size(xs: Array[int32, 3]) -> int32:
    return len(xs)


def go[Factory](x: Factory) -> int32:
    def inner() -> int32:
        # The genexpr's frame is analyzed apart from `go`; `Factory` is still go's type parameter.
        return sum(size(Factory()) for i in range(1))  # tpyc: error(/Cannot infer element type for Factory/)
    return inner()


def main() -> None:
    print(go(1))


main()
