from ._a import X


class Y:
    x: list[X]  # tpyc: error(/Cyclic import: field 'Y\.x' stores 'X' from 'pkg\._a' by value/)

    def __init__(self) -> None:
        self.x = [X()]

    def tag(self) -> str:
        return self.x[0].tag()
