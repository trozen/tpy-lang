# A class pattern naming a `type` alias is refused: CPython raises
# "called match pattern must be a class" when the arm is tried.
from tpy import int32

type Text = str


def check(x: str | int32) -> bool:
    match x:
        case Text():  # tpyc: error(/unknown type 'Text' in match pattern/)
            return True
        case _:
            return False


print(check("a"))
