# `Name[...](...)` and `Name[...].m(...)` mean what the name is, however it was
# imported: a generic class is constructed, a value is indexed.
from prelude import Array, Buf, Maker, Span, cells, dict, fns, int32, list, named, set
from prelude import Array as Fixed
import left
import part_own_names
import part_star


def main() -> None:
    empty = Array[int32, 3]()
    empty[1] = 5
    print("named empty:", empty[0], empty[1], len(empty))
    fixed: Fixed[int32, 2] = Fixed[int32, 2]([1, 2])
    print("named as:", fixed[1])
    xs = list[int32]([1])
    d = dict[str, int32]()
    d["k"] = 2
    print("named containers:", xs, d, len(set[int32]([3, 3])))
    view = Span[int32](xs)
    view[0] = 9
    print("named Span:", xs)
    print("named user generic:", Buf[int32, 4](7).items, Maker[int32].doubled(3))
    # An element of an imported list or dict, changed in place.
    print("named values:", fns[1](5), cells[0].bump(), named["int"].bump())
    print("named values changed:", cells[0].n, named["int"].n)
    part_star.main()
    part_own_names.main()
    print("cycle:", left.built(), cells[1].n)


main()
