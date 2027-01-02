# A class of another module: what its `__del__` calls comes from there. That a library gives its
# `__del__` without a call is tested with `tpy_lower`.
from tpy import *
from noisy import Noisy, Quiet


def modules() -> None:
    a = Noisy(1)
    # The same class without a `__del__`.
    q = Quiet(2)
    print("modules", a.n + q.n)
