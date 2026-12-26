# A name CPython's builtins do not hold needs its import: here an annotation.
def keys(ks: dict_keys[str, int]) -> int:  # tpyc: error(/'dict_keys' requires: from tpy import dict_keys/)
    return len(ks)


print(keys({"a": 1}.keys()))
