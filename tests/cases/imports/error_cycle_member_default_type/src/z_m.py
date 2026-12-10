# The cycle peer that defines the enum a_m's default reads.
import enum
import a_m


class ZE(enum.Enum):
    Y = 2


def pick() -> int:
    return a_m.use(3)
