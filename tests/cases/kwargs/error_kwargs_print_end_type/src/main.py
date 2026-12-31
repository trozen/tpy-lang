# Error: print() end= must be string-typed (parallel to sep=).
def main() -> None:
    print("hello", end=42)  # tpyc: error(/Type mismatch in argument 'end': expected str, got int/)

main()
