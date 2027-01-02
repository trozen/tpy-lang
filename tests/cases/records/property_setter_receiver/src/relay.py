from tpy import Own
from setters import Near


def mk_far() -> Own[Near]:
    return Near()
