# A name a frontend plugin's module defines names its own definition, also
# when tpy has a builtin of that spelling: the IR record `Range`
# (shapes.lrn, built by ../lrn_plugin.py) is what `Range()` constructs and
# what a field typed `Range` holds. A name the module does not declare as
# a type (`list`, a module variable `int32`) leaves the builtin type.
from shapes import Holder, builtin_list, first, pick, read_int32, stock


def main() -> None:
    # IR `lrng = Range()`: the module's record, with its `First` field.
    print("constructor:", first())  # tpyc: ok
    # IR field `R: Range` holds the module's record; mutate it through h.
    h = Holder()
    h.R.First += 4  # tpyc: ok
    print("field:", h.R.First)
    # IR `xs: list[int32] = list()`: the builtin list.
    print("builtin list:", builtin_list())  # tpyc: ok
    # IR module variable `int32` beside `-> int32`: the type stays tpy's.
    print("variable int32:", read_int32())  # tpyc: ok
    # IR enum `_`: the return type, a type argument and the member name it.
    print("enum _:", pick().value)  # tpyc: ok
    # IR `Import(module="store", alias="st")`, read as `st.count`.
    print("module under another name:", stock())  # tpyc: ok
