from tpy import ReturnException


class Broken(Exception):
    pass


class Low(Exception, ReturnException):
    message: str

    def __init__(self, message: str) -> None:
        self.message = message
