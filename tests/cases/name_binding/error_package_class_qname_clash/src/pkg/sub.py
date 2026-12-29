__tpy__ = {"cpp_namespace": "elsewhere"}
from tpy import Own


class Inner:
    n: int = 2


def inner() -> Own[Inner]:
    return Inner()
