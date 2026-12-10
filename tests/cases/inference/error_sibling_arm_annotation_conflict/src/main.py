# Two sibling arms that together first-bind a local annotate it with
# different types: one local has one declared type, so the later
# annotation is refused.
def f(c: bool) -> None:
    if c:
        x: int = 1
    else:
        x: float = 2.5  # tpyc: error(/Conflicting explicit annotations for 'x': 'int' at line 6 vs 'float' at line 8/)
    print(x)


f(True)
