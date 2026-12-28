# A loop variable over a temporary list cannot be kept past the loop; for a class that
# cannot be copied the error offers no `copy()`.
from tpy import Own, int32, nocopy

@nocopy
class N:
    k: int32
    def __init__(self, k: int32) -> None:
        self.k = k

def mk() -> Own[list[N]]:
    return [N(1), N(2)]

def main() -> None:
    keep = N(0)
    for x in mk():
        keep = x  # tpyc: error(/may outlive its storage$/)
    print(keep.k)

main()
