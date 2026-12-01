# `@native(cpp_template=...)` binds a template, not a symbol, so it cannot
# also bind a free function (`function=True`). The other conflicts (a name,
# binding=, cpp_return_type=, a class) are pinned in tpyc/test_parse.py.
from tpy import int32
from tpy.extern import native


@native
class Acc:
    v: int32

    @native(cpp_template="({self}.v + {0})", function=True)  # tpyc: error(/cannot be combined with function=/)
    def plus(self, n: int32) -> int32: ...


def main() -> None:
    print(Acc(1).plus(2))


main()
