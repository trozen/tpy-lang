# Two definitions of `label`: the second is refused at its line.
def label() -> str:
    return "one"

def label() -> str:  # tpyc: error(/'label' is already defined by a function on line 2/)
    return "two"
