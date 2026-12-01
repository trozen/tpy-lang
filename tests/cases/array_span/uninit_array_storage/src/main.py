# Test UninitArrayStorage with value types (int32) and record types (Point).
from tpy import int32, Ptr
from tpy.unsafe import unsafe_load
from tpy.mem import UninitArrayStorage

class Point:
    x: int32
    y: int32

    def __init__(self, x: int32, y: int32):
        self.x = x
        self.y = y

# Value type: int32
storage = UninitArrayStorage[int32, 4]()
storage.init(0, 10)
storage.init(1, 20)
storage.init(2, 30)

print(storage.load(0))
print(storage.load(1))
print(storage.load(2))

# ptr() returns a raw pointer
p: Ptr[int32] = storage.ptr()
print(unsafe_load(p, 0))

storage.drop(0)
storage.drop(1)
storage.drop(2)

# Record type: Point
points = UninitArrayStorage[Point, 3]()
points.init(0, Point(1, 2))
points.init(1, Point(3, 4))

pt: Point = points.load(0)
print(pt.x)
print(pt.y)

pt2: Point = points.load(1)
print(pt2.x)
print(pt2.y)

# load() aliases live storage (not a copy): mutating through the bound
# result is observed on a fresh load of the same slot.
pt.x = 99
print(points.load(0).x)

# Module-level `pt` / `pt2` still name the slots `drop` destroys, so the
# call is warned as one that may invalidate them.
points.drop(0)  # tpyc: warning(/Mutation of 'points' while borrowed/)
points.drop(1)  # tpyc: warning(/Mutation of 'points' while borrowed/)
