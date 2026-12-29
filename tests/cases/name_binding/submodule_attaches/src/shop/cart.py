import shop.price


class Cart:
    n: int

    def __init__(self) -> None:
        self.n = 3

    # The header holds this body, which reads the package, not only `price`.
    def total(self) -> int:
        return self.n * shop.price.base() * shop.rate()  # tpyc: ok
