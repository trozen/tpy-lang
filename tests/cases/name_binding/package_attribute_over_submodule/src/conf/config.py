class Config:
    n: int
    loads: int

    def __init__(self) -> None:
        self.n = 1
        self.loads = 0

    def load(self) -> None:
        self.loads += 1


config = Config()


def show() -> None:
    print("config", config.n)
