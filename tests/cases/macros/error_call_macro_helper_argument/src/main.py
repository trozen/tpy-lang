# An emitted helper's body takes caller values only through its parameters:
# the call's argument syntax inside it is refused.
from bm import helper_paste


def main() -> None:
    x = 3
    print(helper_paste(x))  # tpyc: error(/puts the call's argument syntax into an emitted helper; pass it to the helper as an argument/)


main()
