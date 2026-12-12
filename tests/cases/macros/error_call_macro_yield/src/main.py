# An expansion holding a `yield` the macro wrote (here in a helper body) is
# refused: only a pasted argument may yield.
from bm import yields


def main() -> None:
    yields()  # tpyc: error(/call macro 'yields' expands to a 'yield' outside its arguments/)


main()
