# A field of a `@nocopy` class with `__del__` is set by a local of the constructor, so after its body
# has started. The field is a placeholder till then, which ends nothing.
from tpy import int32, nocopy


@nocopy
class Resource:
    id: int32
    def __init__(self, id: int32) -> None:
        self.id = id
    def __del__(self) -> None:
        print("drop", self.id)


def pick(seed: int32) -> int32:
    return seed + 100


class Holder:
    _r: Resource
    def __init__(self, seed: int32) -> None:
        tmp = pick(seed)
        self._r = Resource(tmp)  # tpyc: ok


def main() -> None:
    h = Holder(1)
    print(h._r.id)


main()
