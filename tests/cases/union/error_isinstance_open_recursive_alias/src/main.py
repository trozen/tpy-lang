# isinstance() on an open instance of a generic recursive alias is refused:
# the check would be decided before the type argument is known
# (BUGS.md#generic-isinstance-open-recursive-alias-folds; CPython True).
from tpy import Own

type Tree[T] = T | list[Tree[T]]


def make() -> Own[Tree[str]]:
    return "a"


def check[T](x: Tree[T]) -> bool:
    return isinstance(x, str)  # tpyc: error(/isinstance\(\) on 'Tree\[T\]' is not supported yet/)


print(check(make()))
