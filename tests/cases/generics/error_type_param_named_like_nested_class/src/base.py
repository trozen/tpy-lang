# A base declaring a nested enum, in a module of its own.
from enum import Enum


class Base:
    class T(Enum):
        A = 0
        B = 1

    def __init__(self) -> None:
        pass
