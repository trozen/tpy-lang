# Iterating a bytes-RETURNING call: the value position admits the call, but the
# for-each arm has no uint8 loop variable over a call source yet, so this
# rejects, as the method twin does (BUGS.md#builtin-method-result-for-rejects).
from tpy import int32


def make() -> bytes:
    return b"ab"


def count() -> int32:
    n = 0
    for x in make():  # tpyc: error(/iter.call_bytes_result/)
        n = n + 1
    return n


def main() -> None:
    print(count())


main()
