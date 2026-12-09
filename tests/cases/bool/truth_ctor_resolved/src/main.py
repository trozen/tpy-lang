# A truth test folds a call as a numeric constant only when its callee
# resolves to a numeric class's constructor: a user `int64` is called.
from typing import Iterator
import part_alias


def int64(v: int) -> int:
    print("called", v)
    return 0


class Probe:
    # Method body position.
    def check(self) -> str:
        return "t" if int64(4) else "f"


def gen() -> Iterator[str]:
    # Generator body position.
    if int64(5):
        yield "gen true"
    else:
        yield "gen false"


def main() -> None:
    # The user's function runs: not the constructor of the same name.
    if int64(7):
        print("if true")
    else:
        print("if false")
    picked = "t" if int64(8) else "f"
    print("ternary", picked)
    n = 0
    while int64(9) and n < 3:  # the loop test calls it each time
        n += 1
    print("while", n)
    kept = [x for x in [1, 2] if int64(x)]
    print("filter", len(kept))
    checked = Probe().check()
    print("method", checked)
    for s in gen():
        print(s)
    part_alias.main()


# Module-level position.
if int64(3):
    print("module true")
else:
    print("module false")
main()
