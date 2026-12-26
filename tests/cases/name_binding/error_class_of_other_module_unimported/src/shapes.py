from tpy import Own


class Box:
    def __init__(self, w: int) -> None:
        self.w = w


def make() -> Own[Box]:
    return Box(1)
