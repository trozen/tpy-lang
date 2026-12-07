# A class type parameter named like its own class is refused: in C++ the class
# name would replace the parameter (BUGS.md#int-tparam-hidden-by-inherited-member).
class Box[Box]:  # tpyc: error(/has the name of its own class/)
    def __init__(self, v: Box) -> None:
        self.v = v


def main() -> None:
    print(Box[int](6).v)


main()
