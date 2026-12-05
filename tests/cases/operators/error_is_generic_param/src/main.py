# `is` between two operands of an unbounded type parameter is refused: an
# instantiation may be a value type, which has no identity; a reference
# bound admits it (BUGS.md#identity-generic-param-rejects).
def same[T](a: T, b: T) -> bool:
    return a is b  # tpyc: error(/'is' \/ 'is not' can only compare objects: 'T' has no bound.*bound it \('T: ReferenceType'\)/)


print(same(1, 2))
