# Star import of a module whose final `__all__` drops a name it copies here.
from aa import *  # tpyc: warning(/CPython's star import copies 'extra' from 'aa' here, .*; 'aa''s final `__all__` leaves it out, so TPy's star import does not bind it/)


def get() -> int:
    return base()
