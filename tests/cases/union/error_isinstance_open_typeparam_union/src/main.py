# isinstance() on a union with an open type parameter member is refused:
# the check would be decided before the type argument is known
# (BUGS.md#isinstance-typeparam-union-member-folds; CPython True).
def check[T](x: T | str) -> bool:
    return isinstance(x, str)  # tpyc: error(/isinstance\(\) on 'T \| str' is not supported yet/)


print(check[int](1))
