# A native record `part_collide.item` beside the submodule of that name,
# whose stub `bump` is reached as `part_collide.item.bump`.
from tpy.extern import native


@native("int32_t")
class item:
    pass
