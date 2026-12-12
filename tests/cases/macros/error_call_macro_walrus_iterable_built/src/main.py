# A walrus the caller wrote, moved by the macro into a comprehension's
# iterable, is refused, as Python refuses the written code.
from bm import paste_iterable


def main() -> None:
    r = paste_iterable((t := [1, 2]))  # tpyc: error(/call macro 'paste_iterable' puts an assignment expression into a comprehension's iterable, which Python does not allow/)
    print(r, t)


main()
