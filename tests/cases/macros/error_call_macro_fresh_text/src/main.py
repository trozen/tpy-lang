# A generated name is never text: formatting one into a string is refused.
from bm import fresh_text


def main() -> None:
    print(fresh_text())  # tpyc: error(/a generated name \(ast.fresh_tmp\) used as text; put it in a name position/)


main()
