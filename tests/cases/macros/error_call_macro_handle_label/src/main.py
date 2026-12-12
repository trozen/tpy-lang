# A generated name labels only a keyword of an emitted helper.
from tpy import int32
from bm import handle_label


def target(v: int32) -> int32:
    return v


def main() -> None:
    print(handle_label(4))  # tpyc: error(/call macro 'handle_label' uses a generated name as the keyword of a call that is not an emitted helper's/)


main()
