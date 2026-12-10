# A parameter default of a non-entry import-cycle member that does not fit
# its slot is reported in that member's file, at the default.
import a_m
import z_m


def main() -> None:
    print(a_m.use(), z_m.pick())


main()
