# Shared across ext-exec and cpy-parity: a field whose class cannot be copied
# is the same object at every read, a write reaches the holder, and the view
# outlives the last direct reference to it.
import field_views_uncopyable as m

o = m.Owner(1)
print(o.handle is o.handle, o.holds is o.holds, o.closes is o.closes)
o.handle.k = 10
o.holds.h.k = 20
o.closes.k = 30
print(o.handle.k, o.holds.h.k, o.closes.k, o.total())

v = o.handle
c = o.closes
del o
v.k += 1
c.k += 1
print(v.k, c.k)
