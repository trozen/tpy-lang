# The result a star-import warning names when a star above holds some or all of
# the names a cycle peer defines too late: TPy reads each from the later star,
# CPython from the earlier one or not at all. (An import above keeps its names:
# `cycle_import_order_warn_star_cause`.)
import pa
import pb
import qa
import qb


def main() -> None:
    pb.main()
    qb.main()


main()
