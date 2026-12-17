# @readonly: a local declared mutable bound from the readonly param is refused
# at the binding (LANGUAGE_FEATURES "Readonly locals"); the unannotated alias
# would stay readonly after the branch merge.
from tpy import int32, readonly

class Box:
    v: int32
    def __init__(self, v: int32) -> None:
        self.v = v

def mutate(b: Box) -> None:
    b.v = int32(99)

@readonly
def observe(flag: bool, p: Box) -> None:
    x: Box = p  # tpyc: error(/Cannot pass readonly\[Box\] as mutable Box in variable 'x' -- declare it 'readonly\[Box\]'/)
    if flag:
        x = p
    else:
        x = Box(int32(1))
    mutate(x)
