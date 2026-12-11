from tpy import Own
from bridge import C


def make() -> Own[C]:
    return C()
