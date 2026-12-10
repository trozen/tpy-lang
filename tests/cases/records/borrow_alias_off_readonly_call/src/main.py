# A field off a `readonly[Mid]` method result binds a const reference that
# sees writes made through the holder.
from tpy import int32, readonly


class Jar:
    x: int32

    def __init__(self, x: int32) -> None:
        self.x = x


class Mid:
    jar: Jar

    def __init__(self, t: int32) -> None:
        self.jar = Jar(t)


class H:
    mid: Mid

    def __init__(self, t: int32) -> None:
        self.mid = Mid(t)

    @readonly
    def peek_ro(self) -> readonly[Mid]:
        return self.mid


def read(h: H) -> int32:
    j = h.peek_ro().jar  # tpyc: ok
    # Mutate after binding, through the holder.
    h.mid.jar.x += 1
    return j.x


def main() -> None:
    print(read(H(5)))


main()
