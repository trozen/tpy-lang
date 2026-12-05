# Pins the pre-existing declaration-order refusal: a bound naming a later type
# parameter is refused at the declaration, so two type parameters bounding
# each other (`U: T, T: U`) never reach an `is` between them
# (BUGS.md#type-param-bound-names-later-param-rejects).
class A:
    def __init__(self) -> None:
        pass


def same[U: T, T: U](a: U, b: T) -> bool:  # tpyc: error(/Type parameter 'U' references 'T' in its bound, but 'T' is declared later/)
    return a is b


x = A()
print(same(x, x))
