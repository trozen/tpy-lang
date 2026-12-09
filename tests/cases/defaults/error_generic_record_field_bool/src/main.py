# A generic class's field default must be of the formed type: 200 is no
# bool.
class Box[T]:
    x: T = 200

    def __init__(self) -> None:
        pass


def main() -> None:
    print(Box[bool]().x)  # tpyc: error(/Type mismatch in field 'x' of 'Box\[bool\]': expected bool, got int/)


main()
