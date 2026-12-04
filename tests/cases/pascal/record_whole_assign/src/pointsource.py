from graph import pointtype
from tpy import Own


def samepoint(p: pointtype) -> pointtype:
    return p


def makepoint() -> Own[pointtype]:
    q = pointtype()
    q.x = 5
    return q
