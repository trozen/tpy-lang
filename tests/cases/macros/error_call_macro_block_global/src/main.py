# A block declares no `global`: like any name a macro builds, `calls` would be
# the calling code's by accident.
from bm import count

calls = 0


def main() -> None:
    count()  # tpyc: error(/call macro 'count' builds the name 'calls' directly/)
    print(calls)


main()
