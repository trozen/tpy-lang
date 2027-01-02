# Shared across the ext-exec and cpy-parity runs: computed reads, setter
# write-through, container/str/bytes/enum property values, read-only write
# and `del` rejection (AttributeError on both sides -- message text differs,
# type matches), and accessor raises crossing as the same exception type.
from array import array

import class_properties as m

r = m.Rect(3, 4)
print(r.area)                  # 12  (computed each read)
print(r.width)                 # 3
r.width = 10                   # setter writes through to the same object
print(r.width, r.area)         # 10 40
print(r.label)                 # rect
print(r.dims)                  # [10, 4]  (fresh list per read on both sides)
d = r.dims
d.append(9)
print(r.dims)                  # [10, 4]  (mutating the copy is invisible)
print(r.blob)                  # b'pb'
print(r.mapping)               # {'w': 10, 'h': 4}
print(r.color is m.Color.RED)  # True    (enum property preserves the singleton)
r.color = m.Color.BLUE
print(r.color is m.Color.BLUE) # True

r.tags = [7, 8]                # non-value setter (lent, copied into the field)
print(r.tags)                  # [7, 8]

try:
    r.area = 99
    print("area write accepted")
except AttributeError:
    print("area write: AttributeError")

try:
    del r.width
    print("del width accepted")
except AttributeError:
    print("del width: AttributeError")

try:
    del r.area
    print("del area accepted")
except AttributeError:
    print("del area: AttributeError")

try:
    r.width = -5
    print("negative width accepted")
except ValueError as e:
    print("setter raise:", e)
print(r.width)                 # 10  (failed set left the value untouched)

s = m.Sink()
i = m.Inner(1)
s.inner = i                    # an exposed class is lent
print(i.x, s.inner)            # 11 11
s.kept = i
print(s.kept)                  # 11
s.opt = i
print(i.x)                     # 21
s.opt = None
print(s.opt)                   # -1
s.point = m.Point(5)
print(s.point)                 # 5
s.maybe = m.Inner(6)
print("maybe", s.maybe)
s.maybe = None
print("maybe", s.maybe)
s.whole = m.Point(8)
print("whole", s.whole.x)
s.data = array("i", [1, 2])
print(s.data)                  # 8
s.owned = [1, 2]
print(s.owned)                 # 2

r.width = 200
try:
    print(r.label)
except ValueError as e:
    print("getter raise:", e)
