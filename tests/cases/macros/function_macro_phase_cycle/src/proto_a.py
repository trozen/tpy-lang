# Import-cycle member: @dynamic protocols inheriting their peer's protocols,
# registered while the peer's declarations are still skeletons.
from typing import Protocol
from tpy import dynamic, int32


def touch() -> int32:
    return 1


from proto_b import Base, Mid


@dynamic
class Child(Base, Protocol):
    pass


# Three levels: `Mid`, a skeleton with no parents yet, inherits `Top`.
@dynamic
class Grand(Mid, Protocol):
    pass
