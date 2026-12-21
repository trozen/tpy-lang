from tpy import Own
from part_cycle import Node
from fixtures import helper
# The cycle peer's star import bound `helper` to the object `fixtures` binds.
from part_cycle import helper  # tpyc: ok


def make() -> Own[Node]:
    return Node()


def label() -> str:
    return helper()
