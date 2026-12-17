# An INT type parameter shadows the module's import of its name, so
# `Factory()` in the class names the type parameter, not the imported
# Array (CPython: TypeError, the type parameter is not callable). The
# refusal names the type parameter.
from tpy import Array as Factory, Array, int32


class Box[Factory: int]:
    def run(self) -> int32:
        xs: Array[int32, 3] = Factory()  # tpyc: error(/'Factory' is a type parameter here, not a value/)
        return len(xs)


def main() -> None:
    print(Box[3]().run())


main()
