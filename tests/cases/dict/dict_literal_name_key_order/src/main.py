# Tripwire for a known parity divergence: a dict literal's name key is read
# after a later value's code runs (BUGS.md#dict-literal-name-key-read-after-value).
# Pins today's output; CPython reads the key first.
from tpy import Own, int32


class C:
    v: int32

    def __init__(self, v: int32) -> None:
        self.v = v


key: int32 = 1


def bump() -> Own[C]:
    global key
    key = 2
    return C(9)


# key order: `bump()` changes `key` before the literal reads it.
def key_call() -> None:
    global key
    key = 1
    d: dict[int32, C] = {key: bump()}  # tpyc: ok
    print("key call", 1 in d, 2 in d)


def main() -> None:
    key_call()


main()
