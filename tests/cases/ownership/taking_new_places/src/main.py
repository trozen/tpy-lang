# Places that take ownership without a coercion of their own, given an object
# nothing else reaches: silent, but for one walrus over its own old value.
import part_calls
import part_chain
import part_closures
import part_raise
import part_repeat
import part_walrus


def main() -> None:
    part_calls.main()
    part_raise.main()
    part_walrus.main()
    part_repeat.main()
    part_chain.main()
    part_closures.main()


main()
