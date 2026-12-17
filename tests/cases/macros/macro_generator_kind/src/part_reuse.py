# The cached quoted method `part_shared` installs, installed in a second
# module: each module's class gets a copy of its own.
from tpy import int32
from genmac import add_pair_sum


@add_pair_sum
class MorePairs:  # tpyc: ok
    def __init__(self) -> None:
        pass


def main() -> None:
    print("reused_cached_quote", MorePairs().pair_sum([(4, 5)]))
