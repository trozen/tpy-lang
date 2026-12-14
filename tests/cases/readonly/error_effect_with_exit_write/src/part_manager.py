class M:
    xs: list[int]

    def __init__(self) -> None:
        self.xs = [1, 2]

    def __enter__(self) -> None:
        pass

    def __exit__(self, exc_type, exc_val, exc_tb) -> None:
        self.xs.append(3)
