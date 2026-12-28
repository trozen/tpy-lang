# An error in the code a block's macro built names the macros it came through:
# the line shows only the call.
from bm import label, show


def main() -> None:
    label("a")
    show(1)  # tpyc: error(/in the expansion of call macro 'label', used by 'show'/)


main()
