# Slots that return something other than `str`: `StrView`, `String`,
# `Own[str]`, `BytesView`, `bytearray` and a generic `T`.
from typing import Protocol
from tpy import BytesView, Own, String, StrView, copy, dynamic, int32
from fixtures import churn


@dynamic
class Viewed(Protocol):
    def title(self) -> StrView: ...
    def __getitem__(self, i: int32) -> StrView: ...
    def __call__(self) -> StrView: ...


# `-> StrView` at a `-> StrView` slot: no copy.
class Cell(Viewed):
    _name: str

    def __init__(self, n: str) -> None:
        self._name = n

    def title(self) -> StrView:
        return self._name

    def __getitem__(self, i: int32) -> StrView:
        return self._name

    def __call__(self) -> StrView:
        return self._name


# A subclass overriding the slot again.
class SubCell(Cell):
    _other: str

    def __init__(self, n: str, other: str) -> None:
        super().__init__(n)
        self._other = other

    def title(self) -> StrView:
        return self._other


@dynamic
class Labelled(Protocol):
    def title(self) -> String: ...


# `-> String` at a `-> String` slot.
class Label(Labelled):
    _name: str

    def __init__(self, n: str) -> None:
        self._name = n

    def title(self) -> String:
        return self._name


@dynamic
class Made(Protocol):
    def title(self) -> Own[str]: ...


# `-> str` and `-> String` at an `-> Own[str]` slot.
class MadeStr(Made):
    def title(self) -> str:
        return "made str " + "m" * 40


class MadeString(Made):
    _name: str

    def __init__(self, n: str) -> None:
        self._name = n

    def title(self) -> String:
        return self._name


@dynamic
class Blob(Protocol):
    def data(self) -> BytesView: ...


# `-> BytesView` at a `-> BytesView` slot.
class Packet(Blob):
    _data: bytes

    def __init__(self, data: bytes) -> None:
        self._data = data

    def data(self) -> BytesView:
        return self._data.strip()


@dynamic
class Buffered(Protocol):
    def buffer(self) -> bytearray: ...


# `-> Own[bytearray]` at a `-> bytearray` slot: a fresh one, by value.
class Maker(Buffered):
    def buffer(self) -> Own[bytearray]:
        return bytearray(b"made buffer")


@dynamic
class Source[T](Protocol):
    def get(self) -> T: ...


# A generic slot `-> T` at `str`, `StrView` and `bytes`.
class StrSource(Source[str]):
    def get(self) -> String:
        return "generic str " + "g" * 40


# `-> String` over an open `-> T`, two classes below the protocol, at `str`.
class Stored[T](Source[T]):
    _value: T

    def __init__(self, value: T) -> None:
        self._value = copy(value)

    def get(self) -> T:
        return self._value


class Renamed[T](Stored[T]):
    def get(self) -> String:
        return "renamed " + "r" * 40


class ViewSource(Source[StrView]):
    _name: str

    def __init__(self, n: str) -> None:
        self._name = n

    def get(self) -> StrView:
        return self._name


class BytesSource(Source[bytes]):
    _data: bytes

    def __init__(self, data: bytes) -> None:
        self._data = data

    def get(self) -> bytes:
        return self._data


def through_viewed(tag: str, v: Viewed) -> None:
    title: StrView = v.title()  # tpyc: ok
    called = v.__call__()
    churn()
    print(tag, "slot:", title, called)


def through_labelled(x: Labelled) -> None:
    title = x.title()
    churn()
    print("string slot:", title)


def through_made(tag: str, m: Made) -> None:
    title = m.title()
    churn()
    print(tag, "slot:", title)


def through_buffered(b: Buffered) -> None:
    print("bytearray slot:", len(b.buffer()))


def through_source(s: Source[str]) -> None:
    text = s.get()
    churn()
    print("generic slot:", text)


def through_blob(b: Blob) -> None:
    data: BytesView = b.data()  # tpyc: ok
    churn()
    print("bytes view slot:", data)


def test_view_slot() -> None:
    cell = Cell("cell " + "c" * 40)
    through_viewed("view", cell)
    title: StrView = cell.title()  # tpyc: ok
    called = cell()
    churn()
    print("view direct:", title, cell[0], called)
    sub = SubCell("sub " + "s" * 40, "other " + "o" * 40)
    through_viewed("subclass", sub)
    again: StrView = sub.title()  # tpyc: ok
    churn()
    print("subclass direct:", again)


def test_string_slot() -> None:
    label = Label("label " + "l" * 40)
    title = label.title()
    churn()
    print("string slot direct:", title)
    through_labelled(label)


def test_own_slot() -> None:
    made = MadeStr()
    title = made.title()
    churn()
    print("own str direct:", title)
    through_made("own str", made)
    through_made("own string", MadeString("made string " + "n" * 40))


def test_bytes_view_slot() -> None:
    packet = Packet(b" packet " + b"k" * 40 + b" ")
    through_blob(packet)
    data: BytesView = packet.data()  # tpyc: ok
    churn()
    print("bytes view direct:", data)


def test_bytearray_slot() -> None:
    maker = Maker()
    through_buffered(maker)
    made = maker.buffer()
    made.append(33)
    print("bytearray direct:", made)


def test_generic_slot() -> None:
    text = StrSource().get()
    views = ViewSource("generic view " + "v" * 40)
    view = views.get()
    blobs = BytesSource(b"generic bytes " + b"b" * 40)
    blob = blobs.get()
    churn()
    print("generic:", text, view, blob)
    through_source(StrSource())
    renamed = Renamed[str]("unused").get()
    churn()
    print("generic open:", renamed)


def main() -> None:
    test_view_slot()
    test_string_slot()
    test_own_slot()
    test_bytes_view_slot()
    test_bytearray_slot()
    test_generic_slot()
