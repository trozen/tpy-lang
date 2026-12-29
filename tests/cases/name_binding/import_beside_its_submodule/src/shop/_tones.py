from enum import Enum


class Shade(Enum):
    LIGHT = 1
    DARK = 2

    @staticmethod
    def darkest() -> 'Shade':
        return Shade.DARK
