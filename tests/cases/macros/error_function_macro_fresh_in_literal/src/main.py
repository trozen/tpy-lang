# A function macro putting a generated name into a string literal is refused.
from bm import fresh_as_text


@fresh_as_text
def f() -> None:  # tpyc: error(/a generated name \('x'\) used as text or in a position that is not a name/)
    print(1)


f()
