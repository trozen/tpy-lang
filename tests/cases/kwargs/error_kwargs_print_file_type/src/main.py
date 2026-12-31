# print() does not take file= yet (TODO.md "What the `print` macro does not do yet").
def main() -> None:
    print("hello", file=42)  # tpyc: error(/print\(\) with 'file=' is not supported yet/)

main()
