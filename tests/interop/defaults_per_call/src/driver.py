# Shared across the ext-exec and cpy-parity runs: an omitted value-class
# argument is the default's value, an explicit one (or None) is passed.
import defaults_per_call as m

print(m.wait(), m.wait(m.Dur(1)), m.wait(d=m.Dur(2)))  # 20000 1000 2000
print(m.maybe(), m.maybe(None), m.maybe(m.Dur(3)))     # 20000 -1 3000
print(m.hue(), m.hue((m.Color.RED, 5)))                 # 24 15
print(m.label(), m.label((m.Color.GREEN, "x")))           # 41 x2
