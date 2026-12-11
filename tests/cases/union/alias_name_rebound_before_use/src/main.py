# A module name is a type alias in an expression only between its `type`
# statement and the next statement that rebinds it: before the statement
# (A) and after a rebinding statement (C, E, G, H, J, K, L, M, N) `|` is
# the integer operator.
A = 1
B = 2
X = A | B  # tpyc: ok
print("before", X)

type A[T] = list[T]

# assignment
type C[T] = list[T]
C = 4
D = 1
Y = C | D  # tpyc: ok
print("rebound", Y)

# tuple target
type E[T] = list[T]
E, F = 4, 1
print("tuple_target", E | F)  # tpyc: ok

# for target
type G[T] = list[T]
for G in [4]:
    pass
print("for_target", G | 1)  # tpyc: ok

# annotated assignment
type H[T] = list[T]
H: int = 4
print("ann_assign", H | 1)  # tpyc: ok

# augmented assignment after a plain one
type J[T] = list[T]
J = 2
J += 2
print("aug_assign", J | 1)  # tpyc: ok


# def
type K[T] = list[T]


def K() -> int:
    return 4


print("def", K() | 1)  # tpyc: ok


# walrus
type L[T] = list[T]
if (L := 4) > 0:
    pass
print("walrus", L | 1)  # tpyc: ok

# except-as binds the name (its end unbinds it); a later assignment
# rebinds it again
type M[T] = list[T]


def boom() -> None:
    raise ValueError("x")


try:
    boom()
except ValueError as M:
    pass
M = 4
print("except_as", M | 1)  # tpyc: ok


# with-as
class Four:
    def __enter__(self) -> int:
        return 4

    def __exit__(self, exc_type, exc_val, exc_tb) -> None:
        pass


type N[T] = list[T]
with Four() as N:
    pass
print("with_as", N | 1)  # tpyc: ok
