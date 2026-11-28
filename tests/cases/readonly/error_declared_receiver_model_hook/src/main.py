# A @model field's type with a plain `__json_encode__` is refused: the encoder
# reads the field through a readonly `self`.
# Rule: docs/LANGUAGE_FEATURES.md "Const method auto-inference".
from __future__ import annotations
from tpy import Own, error_return, int32
from tplib.json import JsonError, JsonReader, JsonWriter
from tplib.json.model import model


class Seconds:
    _value: int32

    def __init__(self, value: int32) -> None:
        self._value = value

    def __eq__(self, other: Seconds) -> bool:
        return self._value == other._value

    def __json_encode__(self, writer: JsonWriter) -> None:
        writer.write_int32(self._value)

    @staticmethod
    @error_return(JsonError)
    def __json_decode__(reader: JsonReader) -> Own[Seconds]:
        return Seconds(int32(reader.read_int()))


@model
class Event:  # tpyc: error(/'Seconds.__json_encode__' is not declared readonly \(defined at main.py:19\); '@model' reaches it through 'self.when', readonly in the generated '__json_encode__' -- if it does not write self, annotate 'self: readonly\[Self\]' \(its parameters stay writable\)/)
    name: str
    when: Seconds


def main() -> None:
    print(Event("deploy", Seconds(3600)).to_json())


main()
