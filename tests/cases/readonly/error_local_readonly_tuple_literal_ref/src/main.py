# A tuple literal holding a reference bound to a tuple local declared readonly
# is refused (BUGS.md#readonly-tuple-literal-local-copies).
from tpy import int32, readonly


def f(xs: list[int32]) -> None:
    t: readonly[tuple[list[int32], int32]] = (xs, 1)  # tpyc: error(/A tuple literal cannot bind 't' declared .*per element \('tuple\[readonly\[list\[int32\]\], int32\]'\)/)
    print(len(t[0]))


f([1])
