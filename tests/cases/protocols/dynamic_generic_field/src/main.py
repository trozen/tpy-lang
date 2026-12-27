# @dynamic protocol type used as generic type argument in record field.
# Verifies codegen emits the resolved type name, not literal "T".
# The parameter is Own[Tagged[Greeter]], so the field takes the object over.
# A plain Tagged[Greeter] parameter compiles too, with a warning that the
# store copies it: a Greeter (abstract @dynamic) has no copy, but Tagged
# stores no T, so a type argument that cannot be copied does not keep
# Tagged from being copied.
from typing import Protocol
from tpy import int32, Own, dynamic

@dynamic
class Greeter(Protocol):
    def greet(self) -> str: ...

class Tagged[T]:
    tag: int32
    def __init__(self, tag: int32):
        self.tag = tag

class Owner:
    item: Tagged[Greeter]
    def __init__(self, item: Own[Tagged[Greeter]]):
        self.item = item

def main() -> None:
    o = Owner(Tagged[Greeter](42))
    print(o.item.tag)

main()
