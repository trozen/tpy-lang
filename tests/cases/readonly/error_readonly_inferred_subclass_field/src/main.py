# A subclass field inferred from a `readonly[int32]` __init__ parameter keeps
# the readonly slot marker as spelled, as a base-less class's field does
# (docs/READONLY_DESIGN.md, "readonly[...] FIELD").
from tpy import int32, readonly

class Base:
    pass

class Child(Base):
    def __init__(self, x: readonly[int32]) -> None:
        self.x = x

def main() -> None:
    c = Child(1)
    c.x = 2  # tpyc: error(/Cannot assign to readonly field 'x'/)
    print(c.x)

main()
