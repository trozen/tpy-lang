from tpy import int32, Own
from fixtures import B


class Near:
    @property
    def near(self) -> int32:
        return 0

    @near.setter
    def near(self, v: B) -> None:
        v.c = None


class Same:
    @property
    def same(self) -> int32:
        return 0

    @same.setter
    def same(self, v: int32) -> None:
        pass


def mk_near() -> Own[Near]:
    return Near()
