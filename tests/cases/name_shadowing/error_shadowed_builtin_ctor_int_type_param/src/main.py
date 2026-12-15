# An INT type parameter shadows the module's import of its name, so
# `Factory()` in the class names the type parameter, not the imported
# Array (CPython: TypeError, the type parameter is not callable). The
# refusal is right; this message is misleading
# (BUGS.md#type-param-not-a-binding).
from tpy import Array as Factory, Array, int32


class Box[Factory: int]:
    def run(self) -> int32:
        xs: Array[int32, 3] = Factory()  # tpyc: error(/Cannot infer element type for Factory/)
        return len(xs)


def main() -> None:
    print(Box[3]().run())


main()
