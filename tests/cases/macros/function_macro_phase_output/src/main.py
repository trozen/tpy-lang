# What expansion emits is part of the module: a genexpr a macro puts in a
# method gets the header file a written one gets, a top-level builder's
# function is visible to a later function macro, and builder-emitted
# declarations are imported by name from another module.
from tpy import int32
from outmac import MakeGenerated, replace_body, saw_generated
from lib import Exported, exported_fn
import part_kwarg


class Summer:
    # The macro's genexpr frame lives in the header (`main_inl.hpp`).
    @replace_body(source="return sum(i for i in range(4))")
    def total(self) -> int32:
        return 0


# A top-level builder emits `generated()` before function macros run.
b = MakeGenerated()
n = b.build()


@saw_generated
def sees_generated() -> int32:
    return 0


def main() -> None:
    print("genexpr", Summer().total())
    print("top_level_builder", n, sees_generated())
    # Imported by name: a builder-emitted record and function.
    r = Exported(1)
    print("imported", r.x, exported_fn())
    part_kwarg.main()


main()
