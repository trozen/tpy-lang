# A class named like a module an `import` binds is a second definition.
# Rule: docs/LANGUAGE_FEATURES.md, Module-level names: one definition.
import time

class time:  # tpyc: error(/'time' is already defined by 'import time' on line 3/)
    value: int

    def __init__(self, v: int):
        self.value = v

def main():
    t = time(99)
    print(t.value)
