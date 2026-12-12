# A module form another macro module made, used by a macro module that does
# not declare that module in macro_deps, is refused.
from bm import save_form
from bm2 import use_form


def main() -> None:
    print(save_form(), use_form())  # tpyc: error(/call macro 'use_form' uses a reference to module 'bdep' that macro module 'bm2' does not declare in macro_deps/)


main()
