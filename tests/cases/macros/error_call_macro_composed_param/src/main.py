# A macro another macro's expansion calls refers to no caller parameter.
from bm import composed_param


class Mod:
    def __init__(self, tag: str) -> None:
        self.tag = tag


def run(m: Mod) -> str:
    return composed_param()  # tpyc: error(/macro 'first_tag' refers to parameter 'm' from a macro another macro's expansion calls; the outer macro passes it as an argument/)


print(run(Mod("x")))
