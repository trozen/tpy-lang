from tpy import readonly


class M:
    xs: list[int]

    def __init__(self) -> None:
        self.xs = [1, 2]

    @readonly(False)
    def __enter__(self) -> int:
        return len(self.xs)

    def __exit__(self, exc_type, exc_val, exc_tb) -> None:
        print("exit", len(self.xs))
