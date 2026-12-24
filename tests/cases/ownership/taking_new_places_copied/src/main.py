# The places of taking_new_places given an object something else still reaches:
# each copies it and says so. Comments give CPython's output, which differs.
import part_bounds
import part_calls
import part_chain
import part_closures
import part_frames
import part_loops
import part_raise
import part_repeat
import part_walrus
from fixtures import P

# A module's name may be read by any function: never dead.
stored: list[P] = []
stored.append(kept := P(1))  # tpyc: warning(/copies P into owned storage/)


held = [P(1)] * 2  # tpyc: warning(/each place gets its own copy of P/)


def main() -> None:
    part_calls.main()
    part_bounds.main()
    part_raise.main()
    part_walrus.main()
    part_repeat.main()
    part_chain.main()
    part_frames.main()
    part_closures.main()
    part_loops.main()


main()
