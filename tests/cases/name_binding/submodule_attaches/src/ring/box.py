import ring


class Box:
    n: int

    def __init__(self, n: int) -> None:
        self.n = n


def box(b: Box) -> None:
    b.n += 1


def twice(b: Box) -> None:
    ring.box(b)
    ring.box(b)
