class B:
    xs: list[int]

    def __init__(self) -> None:
        self.xs = [1, 2]

    def items(self) -> list[int]:
        return self.xs
