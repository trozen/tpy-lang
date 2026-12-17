# A type parameter shadows the module's import of its name, so `Factory()`
# names the type parameter, not the imported Array (CPython: TypeError,
# a type parameter is not callable). The refusal names the type parameter.
from tpy import Array, int32
from tpy import Array as Factory


def go[Factory](x: Factory) -> int32:
    # Straight in the generic's own body.
    xs: Array[int32, 3] = Factory()  # tpyc: error(/'Factory' is a type parameter here, not a value/)
    return len(xs)


def main() -> None:
    print(go(1))


main()
