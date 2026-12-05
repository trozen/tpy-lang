# finally body reads variables the try body assigns; each is bound before the
# try, since an exception may reach the finally before the try body binds it
# (docs/LANGUAGE_FEATURES.md "Exception paths and definite assignment";
# exceptions/error_try_finally_reads_body_name pins the refusal)
from tpy import int32, Own

def get_int() -> int32:
    return 42

def get_str() -> str:
    return "hello"

def get_list() -> Own[list[int32]]:
    return [1, 2, 3]

def main() -> None:
    # int32 -- trivial type
    x = 0
    try:
        x = get_int()
    finally:
        print(x)

    # str (std::string)
    s = ""
    try:
        s = get_str()
    finally:
        print(s)

    # list (std::vector, non-value type)
    items = get_list()
    try:
        items = get_list()
    finally:
        print(len(items))

main()
