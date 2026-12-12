# A macro returning argument syntax it kept from an earlier call is refused.
from bm import kept_arg


def main() -> None:
    print(kept_arg(1) + kept_arg(2))  # tpyc: error(/call macro 'kept_arg' returns syntax of another call \(a node kept from an earlier expansion\); build it anew or paste this call's arguments/)


main()
