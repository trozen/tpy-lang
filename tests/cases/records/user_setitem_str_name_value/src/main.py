# `__setitem__` of a user class whose value is a `str` name, not a literal.
from tpy import int32


class Jar:
    n: int32
    key: str
    value: str

    def __init__(self) -> None:
        self.n = 3
        self.key = ""
        self.value = ""

    def __getitem__(self, key: str) -> str:
        return key + self.value

    def __setitem__(self, key: str, value: str) -> None:
        self.n += 1
        self.key = key
        self.value = value


def use(v: str) -> None:
    j = Jar()
    j["k"] = v  # tpyc: ok
    print(j.n)
    print(j.key)
    print(j.value)
    print(j["given "])


def main() -> None:
    use("v")


main()
