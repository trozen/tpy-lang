# A caller reference inside an emitted helper's body is refused: the helper
# takes caller values as arguments.
from bm import helper_caller_ref

G = 3


def main() -> None:
    print(helper_caller_ref())  # tpyc: error(/puts a reference to the caller's 'G' into an emitted helper; pass it to the helper as an argument/)


main()
