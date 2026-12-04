# Aliases another module's `_` declarations name (`part_resolve`).
from tpy import int32

type Pair = tuple[int32, int32]
type Tree[T] = T | list[Tree[T]]
type First[A, B] = A
