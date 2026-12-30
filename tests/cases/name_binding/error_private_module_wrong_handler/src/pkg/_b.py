from tpy import ReturnException, error_return, int32


class Refused(Exception, ReturnException):
    pass


@error_return(Refused)
def checked(n: int32) -> int32:
    if n < 0:
        raise Refused()
    return n
