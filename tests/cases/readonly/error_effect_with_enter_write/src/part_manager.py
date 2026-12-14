class M:
    xs: list[int]

    def __init__(self) -> None:
        self.xs = [1, 2]

    def __enter__(self) -> None:
        self.xs.append(3)

    def __exit__(self, exc_type, exc_val, exc_tb) -> None:
        pass
