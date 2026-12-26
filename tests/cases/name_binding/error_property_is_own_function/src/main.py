# A module's own `property` above is what `@property` applies.
# A documented restriction: CPython runs it.
def property(f: int) -> int:
    return f


class C:
    @property  # tpyc: error(/'property' on line 8 is read as 'builtins.property', but the definition on line 3 binds it/)
    def v(self) -> int:
        return 1


print(property(3))
