class M:
    xs: list[int]

    def __init__(self) -> None:
        self.xs = [1, 2]

    async def __aenter__(self) -> None:
        self.xs.append(3)

    async def __aexit__(self, exc_type: None, exc_val: None,
                        exc_tb: None) -> None:
        pass
