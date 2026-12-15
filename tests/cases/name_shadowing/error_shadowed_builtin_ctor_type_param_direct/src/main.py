# A type parameter shadows the module's import of its name, so `Factory()`
# names the type parameter, not the imported Array (CPython: TypeError,
# a type parameter is not callable). The refusal is right; this message is
# misleading (BUGS.md#type-param-not-a-binding).
from tpy import Array, int32
from tpy import Array as Factory


def go[Factory](x: Factory) -> int32:
    # Straight in the generic's own body.
    xs: Array[int32, 3] = Factory()  # tpyc: error(/Cannot infer element type for Factory/)
    return len(xs)


def main() -> None:
    print(go(1))


main()
