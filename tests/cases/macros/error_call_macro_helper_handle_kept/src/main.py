# A helper handle is valid only in the call that emitted it: a handle kept
# for a later call is refused.
from bm import kept_helper


def main() -> None:
    print(kept_helper(), kept_helper())  # tpyc: error(/call macro 'kept_helper' uses the handle of helper 'kh' outside the call that emitted it; emit it in this call/)


main()
