# Generic parameters and their defaults at the shapes CPython runs alike: a
# reference `T` the callee writes in place, and `typing.overload` sets whose
# defaults fill type-parameter-typed parameters.
import part_overload
import part_reference_t


def main() -> None:
    part_reference_t.main()
    part_overload.main()


main()
