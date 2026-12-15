# A stub whose qualified name runs through the record of its package's
# same-named member: the call names this module's function, not a member
# of the record `part_collide.item`.
from tpy import int32, pure
from tpy.extern import cpp_template


@pure
@cpp_template("({0} + 1)")
def bump(n: int32) -> int32: ...


def main() -> None:
    print("collide", bump(8))  # tpyc: ok
