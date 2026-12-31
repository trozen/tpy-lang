# print() does not take flush= yet (TODO.md "What the `print` macro does not do yet").
def main() -> None:
    flag = True
    print("hello", flush=flag)  # tpyc: error(/print\(\) with 'flush=' is not supported yet/)

main()
