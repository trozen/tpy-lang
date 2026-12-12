# A helper keyword is that helper's own parameter handle: one of another
# helper is refused (docs/MACRO_DESIGN.md "Single evaluation").
from bm import wrong_label


def main() -> None:
    print(wrong_label(3))  # tpyc: error(/call macro 'wrong_label' passes keyword a generated name to an emitted helper; a helper parameter's keyword is its generated name from ast.fresh_tmp\(\)/)


main()
