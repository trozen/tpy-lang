# A `for` whose view result points into a fresh tuple argument's `str` stays
# refused wherever the call taking the tuple sits in the head -- here the
# receiver of a chained call: the head does not keep the tuple, so the loop
# would read freed storage (BUGS.md#fresh-tuple-arg-view-loop-dangles).
from tpy import String, StrView, int32


class Tool:
    def view_tup(self, t: tuple[str, int32]) -> StrView:
        return t[0]


def main() -> None:
    s = String("  hello")
    tool = Tool()
    out = ""
    for c in tool.view_tup((s + "  abcdefghijklmnopqrstuvwxyz  ", 1)).strip():  # tpyc: error(/iter.call_fresh_tuple_arg/)
        out += str(c)
    print(out)


main()
