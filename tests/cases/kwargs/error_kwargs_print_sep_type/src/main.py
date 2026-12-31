# Error: print() sep=/end= must be string-typed.
def main() -> None:
    print("hello", sep=42)  # tpyc: error(/Type mismatch in argument 'sep': expected str, got int/)

main()
