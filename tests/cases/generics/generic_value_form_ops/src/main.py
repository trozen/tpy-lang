# A compare of two values of one type parameter renders the runtime compare
# (`value_eq<T, T>`): the bare operator's answer, but `!=` asks `__ne__`.
from tpy import int32
from fixtures import Rec
import part_observers
import part_dunders
import part_none
import part_none_sites
import part_none_forms
import part_none_decls


def same[T](a: T, b: T) -> bool:
    return a == b  # tpyc: ok


def differ[T](a: T, b: T) -> bool:
    return a != b  # tpyc: ok


def same_at[T](xs: list[T], i: int32, j: int32) -> bool:
    return same(xs[i], xs[j])


def differ_at[T](xs: list[T], i: int32, j: int32) -> bool:
    return differ(xs[i], xs[j])


def main() -> None:
    xs: list[Rec | None] = [Rec(1), Rec(1), None, None, Rec(2)]
    # distinct-equal objects, the same object, None against an object, None
    # against None, distinct-unequal objects
    print("eq/opt_rec/fn", same_at(xs, 0, 1), same_at(xs, 0, 0),
          same_at(xs, 0, 2), same_at(xs, 2, 3), same_at(xs, 0, 4))
    print("ne/opt_rec/fn", differ_at(xs, 0, 1), differ_at(xs, 0, 2),
          differ_at(xs, 2, 3), differ_at(xs, 0, 4))
    part_observers.main()
    part_dunders.main()
    part_none.main()
    part_none_sites.main()
    part_none_forms.main()
    part_none_decls.main()


main()
