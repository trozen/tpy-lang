# A builder holder naming a record emitted after it, over a @nocopy class, is not copyable
# (LANGUAGE_FEATURES.md "Nocopy propagation").
from tpy import copy, int32, nocopy
from _trait_builders import HolderConfig


@nocopy
class Res:
    v: int32


def main() -> None:
    cfg = HolderConfig()
    # The first add emits the holder and the copying function.
    cfg.add("host", "localhost")  # tpyc: error(/Cannot copy non-copyable type '\w+' \(field 'item' has non-copyable type/)
    built = cfg.build()
    print(built.host)


main()
