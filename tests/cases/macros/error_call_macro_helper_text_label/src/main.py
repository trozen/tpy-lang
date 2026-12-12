# A helper keyword is its parameter's generated name: a keyword spelled as
# text is refused.
from bm import helper_label


def main() -> None:
    print(helper_label(9))  # tpyc: error(/passes keyword 'v' to an emitted helper; a helper parameter's keyword is its generated name from ast.fresh_tmp\(\)/)


main()
