# A walrus in a generator expression binds `T` in the generic it is written
# in, so the genexpr's earlier read of `T` is a read before that binding; the
# diagnostic names the generic, not the genexpr's synthesized frame.
def go[T](x: T) -> int:
    return sum((T := i) for i in range(3) if T > 0)  # tpyc: error(/'T' is read before it is bound on line 5: .* does not see the type parameter 'T' of 'go'; rename one of them/)


def main() -> None:
    print(go(1))


main()
