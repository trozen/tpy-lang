# `eb` took E from `other` above its star import of the suspended `ea`: the
# explicit import is E's one meaning, as under CPython, so nothing warns.
from other import E
from ea import *  # tpyc: ok


def main() -> None:
    print("earlier import:", E().v)
