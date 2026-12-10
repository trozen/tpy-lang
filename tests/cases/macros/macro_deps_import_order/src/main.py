# A macro module's `macro_deps` modules initialize at the macro module's
# import, in the compiled program and under CPython alike; two macro modules
# may each declare their own.
from mac_a import label_a  # loads dep_a here: "dep_a init" prints first
from mac_b import label_b  # loads dep_b here
print("main: after macro imports")


def main() -> None:
    print("main:", label_a(), label_b())


main()
