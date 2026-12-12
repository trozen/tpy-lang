# Names a macro reaches through macro_deps (a cached AST, a name-filtered
# entry), a caller global through caller_ref, and emitted helpers.
from hm import bump_helper, caller_count, const_of, dep_name, dep_ten

COUNT = 42


def main() -> None:
    # an unannotated module variable through caller_ref
    print("caller_ref module variable", caller_count())  # tpyc: ok
    # a cached AST, expanded twice
    print("cached ast", dep_ten(), dep_ten())  # tpyc: ok
    # a name-filtered macro_deps entry
    print("dep name", dep_name(4))  # tpyc: ok
    # a helper body local
    print("helper local", bump_helper(3))  # tpyc: ok
    flag = False
    if flag:
        # only a dead arm uses this definition of `const`
        print(const_of(1))  # tpyc: ok
    # the same definition twice: one helper
    print("helper shared", const_of(2), const_of(2))  # tpyc: ok
