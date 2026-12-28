# A program whose call macro gives statements passes the front end and is
# refused before its C++ is generated, at the call.
from bm import show


def main(n: int) -> None:
    show(n + 1)  # tpyc: error(/call macro 'show' expands to statements, which C\+\+ code generation does not support yet/)


main(1)
