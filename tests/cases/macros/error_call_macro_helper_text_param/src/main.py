# A helper parameter is a generated name: one spelled as text is refused.
from bm import text_param


def main() -> None:
    print(text_param())  # tpyc: error(/call macro 'text_param' emits 'tp' with parameter 'n'; a helper parameter is a generated name from ast.fresh_tmp\(\)/)


main()
