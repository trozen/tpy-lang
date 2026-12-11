# The declarations around parameter defaults computed at each call: no C++
# declaration writes such a default (nor one before it), every TPy call
# passes it, and C++ that calls with no argument meets a delegating
# zero-argument constructor; import cycles, C-linkage prototypes and
# methods C++ calls with fewer arguments around them.
import cyc_a
import part_clink
import part_header
import part_packs_factory
import part_short_calls
import selfimp


def main() -> None:
    part_header.main()
    cyc_a.main()
    part_short_calls.main()
    part_clink.main()
    selfimp.main()
    part_packs_factory.main()


main()
