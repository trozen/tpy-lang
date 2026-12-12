# A module whose function the handle-caching function macro rewrites and
# whose class keeps a class macro's generated name.
from tpy import int32
from nmk import seed_handle, with_local


@with_local
def seed() -> int32:
    return 9


@seed_handle
class Seeded:
    pass
