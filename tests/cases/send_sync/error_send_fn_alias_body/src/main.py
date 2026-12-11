# `Send[Fn[...]]` in a type alias body keeps its own refusal text when the
# alias step asks the assertion after the records are solved.
from tpy import Send, Fn, int32

type A = Send[Fn[[], int32]]  # tpyc: error(/Send\[Fn\[\.\.\.\]\] is not supported -- Fn lowers to a template parameter/)


def main() -> None:
    print(7)


main()
