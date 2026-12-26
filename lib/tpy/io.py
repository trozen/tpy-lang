# io -- in-memory text/binary buffers and the IO protocol surface.
#
# v1 surface: StringIO, BytesIO, plus the IO protocols from tpy core
# (Readable / Writable / BinaryReadable / BinaryWritable / Seekable /
# Closable) which both buffer types explicitly conform to. Users can
# write `def f(fp: io.Writable): ...` etc. SEEK_SET/CUR/END are exposed
# (bound to the os runtime's seek-constant globals via native_global).
# Over file descriptors: FileIO (raw), BufferedReader and BufferedWriter.
#
# Storage strategies:
#   - StringIO: list[str] chunks. Fast append-at-end; mid-buffer writes
#     and reads collapse to a single chunk first.
#   - BytesIO: list[bytes] chunks (mirrors StringIO): appends never
#     move earlier bytes, and a read of the whole buffer is one join.
#
# v1 divergences from CPython, all documented:
#   - seek past end is clamped to total (CPython back-fills with NUL/0).
#   - newline= / encoding= / errors= kwargs not supported.
#   - read(size) counts bytes, not codepoints (TPy-wide str-indexing
#     divergence; matches CPython for ASCII).
#   - close() drops the buffer; CPython matches.
#   - getvalue() does not collapse chunks (avoids unsolicited mutation).
#
__tpy__ = {"cpp_namespace": "tpystd::io"}
from builtins import BlockingIOError
from typing import Final, Iterator, Protocol
from tpy import (
    int32, int64, Own, nocopy, dynamic, readonly,
    Writable, Readable, BinaryWritable, BinaryReadable,
    Seekable, Closable,
)
from tpy.extern import native_global
from tplib.box import Box
import errno
import os
import _interrupt


# CPython's io.DEFAULT_BUFFER_SIZE: chunk size for raw reads / the default
# BufferedReader buffer.
DEFAULT_BUFFER_SIZE: Final[int32] = 8192


# SEEK_SET/CUR/END names are <cstdio> macros, so they can't be emitted as C++
# symbols; bind via native_global to the os runtime's int32 seek globals (same
# POSIX 0/1/2, int32 to match io.seek's whence; always linked).
SEEK_SET: Final[int32] = native_global("tpy::stdlib::os::kc_seek_set32")
SEEK_CUR: Final[int32] = native_global("tpy::stdlib::os::kc_seek_cur32")
SEEK_END: Final[int32] = native_global("tpy::stdlib::os::kc_seek_end32")
_SEEK_SET: int32 = 0
_SEEK_CUR: int32 = 1
_SEEK_END: int32 = 2
_BAD_FILEIO_MODE: Final[str] = ("Must have exactly one of create/read/write/"
                                "append mode and at most one plus")


@nocopy
class StringIO(Writable, Readable, Seekable, Closable):
    _chunks: list[str]
    _pos: int32
    _total: int32
    _closed: bool

    def __init__(self, initial: str = "") -> None:
        self._chunks = []
        if len(initial) > 0:
            self._chunks.append(str(initial))
        self._pos = 0
        self._total = int32(len(initial))
        self._closed = False

    def write(self, s: str) -> int32:
        self._check_open()
        n: int32 = int32(len(s))
        if n == 0:
            return n
        # Param `s: str` arrives as std::string_view; the chunks list stores
        # owned strings, so wrap with `str(...)` to materialize.
        owned: str = str(s)
        if self._pos == self._total:
            # Fast path: append-at-end. The dominant pattern (build payload
            # then getvalue / read) stays O(1) per write here.
            self._chunks.append(owned)
            self._total = self._total + n
            self._pos = self._total
            return n
        # Slow path: mid-buffer overwrite. Collapse + splice + re-store as
        # a single chunk; subsequent appends rejoin the fast path.
        self._collapse()
        buf: str = self._chunks[0]
        end: int32 = self._pos + n
        prefix: str = buf[:self._pos]
        if end < int32(len(buf)):
            tail: str = buf[end:]
            new_buf: str = prefix + owned + tail
        else:
            new_buf = prefix + owned
        self._chunks = [new_buf]
        self._total = int32(len(new_buf))
        self._pos = end
        return n

    def read(self, size: int32 = -1) -> str:
        self._check_open()
        if self._pos >= self._total or size == 0:
            return ""
        self._collapse()
        # Byte-indexed slice (codepoint vs byte divergence for non-ASCII is
        # TPy-wide str indexing, not specific to read). `_total - _pos` instead
        # of `_pos + size` avoids int32 overflow when both are large.
        if size < 0 or size >= self._total - self._pos:
            out: str = self._chunks[0][self._pos:]
            self._pos = self._total
        else:
            stop: int32 = self._pos + size
            out = self._chunks[0][self._pos:stop]
            self._pos = stop
        return out

    def readline(self) -> str:
        self._check_open()
        if self._pos >= self._total:
            return ""
        self._collapse()
        buf: str = self._chunks[0]
        # str.find takes no `start` arg today (per BUGS.md / surface gap):
        # search the suffix and adjust the offset back into buf.
        suffix: str = buf[self._pos:]
        rel: int32 = suffix.find("\n")
        if rel < 0:
            out: str = suffix
            self._pos = self._total
        else:
            stop: int32 = self._pos + rel + 1
            out = buf[self._pos:stop]
            self._pos = stop
        return out

    def readlines(self) -> Own[list[str]]:
        # Inlined readline loop instead of `for line in self:` to side-step
        # readonly auto-deduction picking the const __iter__ overload.
        out: list[str] = []
        while True:
            line: str = self.readline()
            if not line:
                break
            out.append(line)
        return out

    def __iter__(self) -> Iterator[str]:
        while True:
            line: str = self.readline()
            if not line:
                return
            yield line

    def getvalue(self) -> str:
        self._check_open()
        if len(self._chunks) == 0:
            return ""
        if len(self._chunks) == 1:
            return self._chunks[0]
        return "".join(self._chunks)

    @readonly
    def tell(self) -> int32:
        self._check_open()
        return self._pos

    def seek(self, pos: int32, whence: int32 = 0) -> int32:
        self._check_open()
        new_pos: int32 = 0
        if whence == _SEEK_SET:
            new_pos = pos
        elif whence == _SEEK_CUR:
            new_pos = self._pos + pos
        elif whence == _SEEK_END:
            new_pos = self._total + pos
        else:
            raise ValueError("invalid whence")
        if new_pos < 0:
            raise ValueError("negative seek position")
        # v1: clamp seek-past-end to total. CPython would back-fill on
        # the next write; revisit when there's a real consumer.
        if new_pos > self._total:
            new_pos = self._total
        self._pos = new_pos
        return self._pos

    def truncate(self, size: int32 = -1) -> int32:
        self._check_open()
        n: int32 = size if size >= 0 else self._pos
        if n >= self._total:
            return self._total
        self._collapse()
        if n == 0:
            self._chunks = []
        else:
            self._chunks = [self._chunks[0][:n]]
        self._total = n
        if self._pos > n:
            self._pos = n
        return n

    @readonly
    def flush(self) -> None:
        self._check_open()

    def close(self) -> None:
        self._closed = True
        self._chunks = []
        self._total = 0
        self._pos = 0

    @property
    def closed(self) -> bool:
        return self._closed

    @readonly
    def readable(self) -> bool:
        self._check_open()
        return True

    @readonly
    def writable(self) -> bool:
        self._check_open()
        return True

    @readonly
    def seekable(self) -> bool:
        self._check_open()
        return True

    def __enter__(self) -> "StringIO":
        return self

    def __exit__(self, exc_type, exc_val, exc_tb) -> None:
        self.close()

    def _collapse(self) -> None:
        # After this, _chunks has exactly one element holding the full buffer
        # (or is empty if total is 0).
        if len(self._chunks) > 1:
            self._chunks = ["".join(self._chunks)]
        elif len(self._chunks) == 0 and self._total > 0:
            # Defensive: invariant says this can't happen, but keep readers
            # robust against hand-edited state.
            self._chunks = [""]

    @readonly
    def _check_open(self) -> None:
        if self._closed:
            # CPython StringIO drops the trailing period; BytesIO keeps it.
            # We match both quirks for byte-identical cpy-phase output.
            raise ValueError("I/O operation on closed file")


@nocopy
class BytesIO(BinaryWritable, BinaryReadable, Seekable, Closable):
    _chunks: list[bytes]
    _pos: int32
    _total: int32
    _closed: bool

    def __init__(self, initial: bytes | None = None) -> None:
        self._chunks = []
        self._pos = 0
        self._total = 0
        if initial is not None and len(initial) > 0:
            self._chunks.append(bytes(initial))
            self._total = int32(len(initial))
        self._closed = False

    def write(self, data: bytes) -> int32:
        self._check_open()
        n: int32 = int32(len(data))
        if n == 0:
            return n
        # Param `data: bytes` arrives as std::span<const uint8_t>; chunks list
        # stores owned bytes, so wrap with `bytes(...)` to materialize.
        owned: bytes = bytes(data)
        if self._pos == self._total:
            self._chunks.append(owned)
            self._total = self._total + n
            self._pos = self._total
            return n
        self._collapse()
        buf: bytes = self._chunks[0]
        end: int32 = self._pos + n
        # bytes slicing: basic_slice returns BytesView; concat needs bytes.
        # Wrap each slice with bytes(...) so '+' resolves to bytes+bytes.
        prefix: bytes = bytes(buf[:self._pos])
        if end < int32(len(buf)):
            tail: bytes = bytes(buf[end:])
            new_buf: bytes = prefix + owned + tail
        else:
            new_buf = prefix + owned
        self._chunks = [new_buf]
        self._total = int32(len(new_buf))
        self._pos = end
        return n

    def read(self, size: int32 = -1) -> bytes:
        self._check_open()
        if self._pos >= self._total or size == 0:
            return b""
        self._collapse()
        # `_total - _pos` instead of `_pos + size` avoids int32 overflow.
        if size < 0 or size >= self._total - self._pos:
            out: bytes = bytes(self._chunks[0][self._pos:])
            self._pos = self._total
        else:
            stop: int32 = self._pos + size
            out = bytes(self._chunks[0][self._pos:stop])
            self._pos = stop
        return out

    def readline(self) -> bytes:
        self._check_open()
        if self._pos >= self._total:
            return b""
        self._collapse()
        buf: bytes = self._chunks[0]
        # Same start-arg gap as str.find: search the suffix and adjust.
        suffix: bytes = bytes(buf[self._pos:])
        rel: int32 = suffix.find(b"\n")
        if rel < 0:
            out: bytes = suffix
            self._pos = self._total
        else:
            stop: int32 = self._pos + rel + 1
            out = bytes(buf[self._pos:stop])
            self._pos = stop
        return out

    def readlines(self) -> Own[list[bytes]]:
        out: list[bytes] = []
        while True:
            line: bytes = self.readline()
            if len(line) == 0:
                break
            out.append(line)
        return out

    def __iter__(self) -> Iterator[bytes]:
        while True:
            line: bytes = self.readline()
            if len(line) == 0:
                return
            yield line

    def getvalue(self) -> bytes:
        self._check_open()
        if len(self._chunks) == 0:
            return b""
        if len(self._chunks) == 1:
            return self._chunks[0]
        return b"".join(self._chunks)

    @readonly
    def tell(self) -> int32:
        self._check_open()
        return self._pos

    def seek(self, pos: int32, whence: int32 = 0) -> int32:
        self._check_open()
        new_pos: int32 = 0
        if whence == _SEEK_SET:
            new_pos = pos
        elif whence == _SEEK_CUR:
            new_pos = self._pos + pos
        elif whence == _SEEK_END:
            new_pos = self._total + pos
        else:
            raise ValueError("invalid whence")
        if new_pos < 0:
            raise ValueError("negative seek position")
        if new_pos > self._total:
            new_pos = self._total
        self._pos = new_pos
        return self._pos

    def truncate(self, size: int32 = -1) -> int32:
        self._check_open()
        n: int32 = size if size >= 0 else self._pos
        if n >= self._total:
            return self._total
        self._collapse()
        if n == 0:
            self._chunks = []
        else:
            self._chunks = [bytes(self._chunks[0][:n])]
        self._total = n
        if self._pos > n:
            self._pos = n
        return n

    @readonly
    def flush(self) -> None:
        self._check_open()

    def close(self) -> None:
        self._closed = True
        self._chunks = []
        self._total = 0
        self._pos = 0

    @property
    def closed(self) -> bool:
        return self._closed

    @readonly
    def readable(self) -> bool:
        self._check_open()
        return True

    @readonly
    def writable(self) -> bool:
        self._check_open()
        return True

    @readonly
    def seekable(self) -> bool:
        self._check_open()
        return True

    def __enter__(self) -> "BytesIO":
        return self

    def __exit__(self, exc_type, exc_val, exc_tb) -> None:
        self.close()

    def _collapse(self) -> None:
        if len(self._chunks) > 1:
            self._chunks = [b"".join(self._chunks)]
        elif len(self._chunks) == 0 and self._total > 0:
            self._chunks = [b""]

    @readonly
    def _check_open(self) -> None:
        if self._closed:
            raise ValueError("I/O operation on closed file.")


def _fileio_mode(mode: str) -> tuple[bool, bool, bool]:
    """(readable, writable, appending) for a FileIO mode string, scanned like
    CPython's fileio_init: the first offending character decides the error."""
    rwxa = False
    plus = False
    readable = False
    writable = False
    appending = False
    for c in mode:
        if c == "r" or c == "w" or c == "x" or c == "a":
            if rwxa:
                raise ValueError(_BAD_FILEIO_MODE)
            rwxa = True
            if c == "r":
                readable = True
            else:
                writable = True
                appending = c == "a"
        elif c == "+":
            if plus:
                raise ValueError(_BAD_FILEIO_MODE)
            plus = True
        elif c != "b":
            raise ValueError("invalid mode: " + mode)
    if not rwxa:
        raise ValueError(_BAD_FILEIO_MODE)
    if plus:
        return (True, True, appending)
    return (readable, writable, appending)


@nocopy
class FileIO:
    """Raw unbuffered binary I/O over an OS file descriptor.

    Adopts an existing fd (from os.pipe / os.dup / socket.fileno) -- the
    raw layer under BufferedReader / BufferedWriter, mirroring CPython's
    io.FileIO. `mode` ("r" default, "w", "a", "x", "+", "b") sets what
    readable()/writable() report and which of read/write are allowed; the fd
    is adopted as is (no truncation), except that "a" seeks it to the end, as
    CPython does (a pipe or socket, which cannot seek, is left alone). read(size)
    issues a single os.read (may return fewer than size bytes, like read(2));
    read(-1) drains to EOF; write() issues a single os.write and returns the
    count it took, which may be short. With closefd=True (default)
    close()/__del__ close the fd; pass closefd=False to use an fd owned
    elsewhere.

    `interruptible=True` is for the creator of a fd no other reader or writer
    shares (a subprocess pipe end): each raw read and write then first waits
    for the fd together with a Ctrl-C, so a read or write that would block
    raises KeyboardInterrupt instead of sleeping through it. Only while the
    fd is in blocking mode: after `os.set_blocking(f.fileno(), False)` the
    call raises BlockingIOError at once, as before. An adopted fd keeps the
    plain calls: it may be shared, where such a wait would change what
    read() and write() do.

    Not declared BinaryReadable: it has read()/close() but no readline (the
    raw layer never line-splits -- BufferedReader does), and BufferedReader
    holds it as a concrete field, so no protocol erasure is needed.
    """

    # -1 sentinel marks closed/moved-from so __del__ won't double-close.
    _fd: int64 = -1
    _closefd: bool
    _closed: bool
    _readable: bool
    _writable: bool
    # When the fd is a socket in timeout mode, a recv-timeout surfaces as an
    # EAGAIN/BlockingIOError from os.read; map it to TimeoutError so the
    # makefile/BufferedReader read path matches CPython's socket.timeout.
    _timeout_mode: bool
    _interruptible: bool

    def __init__(self, fd: int64, mode: str = "r", closefd: bool = True,
                 timeout_mode: bool = False,
                 interruptible: bool = False) -> None:
        # CPython checks the fd before the mode.
        if fd < 0:
            raise ValueError("negative file descriptor")
        access = _fileio_mode(mode)
        self._fd = fd
        self._closefd = closefd
        self._closed = False
        self._readable = access[0]
        self._writable = access[1]
        self._timeout_mode = timeout_mode
        self._interruptible = interruptible
        if access[2]:
            try:
                os.lseek(fd, 0, os.SEEK_END)
            except OSError as e:
                if e.errno != errno.ESPIPE:
                    raise

    def __del__(self) -> None:
        # CPython's finalizer drops a close error; an exception escaping
        # __del__ would end the program.
        try:
            self.close()
        except OSError:
            pass

    @readonly
    def read(self, size: int32 = -1) -> bytes:
        self._check_open()
        if not self._readable:
            # CPython raises io.UnsupportedOperation, which TPy does not
            # define; OSError is one of its two bases.
            raise OSError("File not open for reading")
        if size < 0:
            return self._readall()
        if size == 0:
            return b""
        return self._os_read(int64(size))

    @readonly
    def write(self, data: bytes) -> int32:
        self._check_open()
        if not self._writable:
            raise OSError("File not open for writing")
        if len(data) > 0 and self._waits_for_interrupt():
            _interrupt.before_write(int32(self._fd))
        return int32(os.write(self._fd, data))

    # The mode is asked of the fd each time: `os.set_blocking` on fileno()
    # can change it, and a wait in front of a non-blocking call would turn
    # its BlockingIOError into a hang. `deliverable()` first, so a thread no
    # Ctrl-C reaches pays nothing.
    @readonly
    def _waits_for_interrupt(self) -> bool:
        return (self._interruptible and _interrupt.deliverable()
                and os.get_blocking(self._fd))

    @readonly
    def flush(self) -> None:
        self._check_open()

    @readonly
    def _readall(self) -> bytes:
        # Join once at the end: appending each chunk would copy the whole
        # result per chunk.
        chunks: list[bytes] = []
        while True:
            chunk = self._os_read(int64(DEFAULT_BUFFER_SIZE))
            if len(chunk) == 0:
                break
            chunks.append(chunk)
        return b"".join(chunks)

    @readonly
    def _os_read(self, n: int64) -> bytes:
        if self._waits_for_interrupt():
            _interrupt.before_read(int32(self._fd))
        if not self._timeout_mode:
            return os.read(self._fd, n)
        try:
            return os.read(self._fd, n)
        except BlockingIOError:
            # SO_RCVTIMEO elapsed on a blocking socket fd -> CPython's
            # socket.timeout, i.e. TimeoutError("timed out").
            raise TimeoutError("timed out")

    @readonly
    def readable(self) -> bool:
        self._check_open()
        return self._readable

    @readonly
    def writable(self) -> bool:
        self._check_open()
        return self._writable

    @readonly
    def fileno(self) -> int64:
        self._check_open()
        return self._fd

    def close(self) -> None:
        if self._closed:
            return
        # The fd is given up before os.close, so a failing close leaves the
        # object closed and the finalizer cannot close the fd number again.
        fd = self._fd
        self._fd = -1
        self._closed = True
        if self._closefd and fd >= 0:
            os.close(fd)

    @property
    def closed(self) -> bool:
        return self._closed

    def __enter__(self) -> "FileIO":
        return self

    def __exit__(self, exc_type, exc_val, exc_tb) -> None:
        self.close()

    @readonly
    def _check_open(self) -> None:
        if self._closed:
            raise ValueError("I/O operation on closed file")


@dynamic
class RawBinaryIO(Protocol):
    """The raw byte source under a BufferedReader: a single `read(n)` chunk
    plus `close`. A @dynamic protocol (not a concrete field) so the source can
    be an fd-backed reader *or* a userspace decrypting one without a type
    parameter leaking up through the consumers. CPython's
    BufferedReader-over-RawIOBase shape."""
    def read(self, size: int32 = -1) -> bytes: ...
    def close(self) -> None: ...


@nocopy
class BufferedReader(BinaryReadable, Closable):
    """Buffered binary reader over a raw byte source (CPython io.BufferedReader).

    Fills an owned bytes buffer from the raw source in `buffer_size` chunks;
    read()/readline() serve from it, refilling on demand: read(size>=0)
    blocks until `size` bytes are buffered or EOF; read(-1) drains to EOF.
    Unread bytes are `_buf[_pos:]`, so a read advances an offset instead of
    copying the rest of the buffer, and a fill collects its raw chunks and
    joins them once -- reading n bytes costs O(n) however they are split.
    """

    _raw: Box[RawBinaryIO]
    _buf: bytes
    _pos: int32
    _eof: bool
    _buffer_size: int32
    _closed: bool

    def __init__(self, raw: Own[RawBinaryIO],
                 buffer_size: int32 = DEFAULT_BUFFER_SIZE) -> None:
        # `_raw` is non-default-constructible, so it must be assigned before
        # any other statement (the buffer_size guard) runs.
        self._raw = Box(raw)
        self._buf = b""
        self._pos = 0
        self._eof = False
        self._buffer_size = buffer_size
        self._closed = False
        if buffer_size <= 0:
            raise ValueError("buffer size must be strictly positive")

    @readonly
    def _available(self) -> int32:
        return len(self._buf) - self._pos

    @readonly
    def _newline_at(self) -> int32:
        # Index of the first unread `\n`, relative to `_pos`; -1 if none.
        # bytes.find takes no start argument (BUGS.md#str-search-start-end-args),
        # so search the unread view.
        return self._buf[self._pos:].find(b"\n")

    def _fill(self, want: int32, to_newline: bool) -> None:
        """Read raw chunks until `want` bytes are unread (`want < 0`: until
        EOF), or with `to_newline` until a chunk brings a newline."""
        if self._eof:
            return
        have = self._available()
        # Appended, not a one-element literal, so the leftover is moved in
        # (BUGS.md#list-literal-owned-elem-initializer-copy).
        parts: list[bytes] = []
        parts.append(bytes(self._buf[self._pos:]))
        # A raw read that raises (a Ctrl-C, a timeout) must not drop the
        # chunks read before it: they are gone from the fd.
        try:
            while want < 0 or have < want:
                chunk = self._raw.read(self._buffer_size)
                if len(chunk) == 0:
                    self._eof = True
                    break
                have += len(chunk)
                found = to_newline and chunk.find(b"\n") >= 0
                parts.append(chunk)
                if found:
                    break
        finally:
            self._buf = b"".join(parts)
            self._pos = 0

    def _take(self, n: int32) -> bytes:
        head = bytes(self._buf[self._pos:self._pos + n])
        self._pos += n
        if self._pos == len(self._buf):
            self._buf = b""
            self._pos = 0
        return head

    def read(self, size: int32 = -1) -> bytes:
        # CPython validates the length before the closed state.
        if size < -1:
            raise ValueError("read length must be non-negative or -1")
        self._check_open()
        if size < 0:
            self._fill(-1, False)
            return self._take(self._available())
        if self._available() < size:
            self._fill(size, False)
        take = size if size < self._available() else self._available()
        return self._take(take)

    def readline(self, size: int32 = -1) -> bytes:
        """Read through the next `\\n` (included) or EOF; at most `size`
        bytes when `size >= 0`. Matches CPython's BufferedReader.readline."""
        self._check_open()
        idx = self._newline_at()
        if idx < 0 and (size < 0 or self._available() < size):
            self._fill(size, True)
            idx = self._newline_at()
        stop = idx + 1 if idx >= 0 else self._available()
        if size >= 0 and size < stop:
            stop = size
        return self._take(stop)

    def readlines(self) -> Own[list[bytes]]:
        out: list[bytes] = []
        while True:
            line = self.readline()
            if len(line) == 0:
                break
            out.append(line)
        return out

    def __iter__(self) -> Iterator[bytes]:
        while True:
            line = self.readline()
            if len(line) == 0:
                return
            yield line

    @readonly
    def readable(self) -> bool:
        # CPython asks the raw stream, whose closed check has no period.
        if self._closed:
            raise ValueError("I/O operation on closed file")
        return True

    def close(self) -> None:
        if not self._closed:
            self._closed = True
            self._raw.close()
            self._buf = b""
            self._pos = 0

    @property
    def closed(self) -> bool:
        return self._closed

    def __enter__(self) -> "BufferedReader":
        return self

    def __exit__(self, exc_type, exc_val, exc_tb) -> None:
        self.close()

    @readonly
    def _check_open(self) -> None:
        if self._closed:
            raise ValueError("I/O operation on closed file.")


@dynamic
class RawBinaryWriter(Protocol):
    """The raw byte sink under a BufferedWriter: a single `write` that may
    take fewer bytes than offered, plus `close` and `fileno`. @dynamic for
    the same reason as RawBinaryIO."""
    def write(self, data: bytes) -> int32: ...
    def close(self) -> None: ...
    def fileno(self) -> int64: ...


@nocopy
class BufferedWriter(BinaryWritable, Closable):
    """Buffered binary writer over a raw byte sink (CPython io.BufferedWriter).

    write() returns len(data) and holds the bytes until the buffer would
    overflow, flush(), or close(); a write larger than the buffer goes to the
    raw sink directly (only a tail of at most `buffer_size` bytes is kept).
    Raw writes are looped until the sink took everything, so a raw error
    (BrokenPipeError on a pipe whose reader is gone) surfaces from flush(),
    close() or the write that triggered the flush -- and the bytes the sink
    did not take stay buffered. Pending bytes are `_parts`, joined once per
    flush, so buffering n bytes costs O(n) however they are split.
    """

    _raw: Box[RawBinaryWriter]
    _parts: list[bytes]
    _pending: int32
    _buffer_size: int32
    _closed: bool

    def __init__(self, raw: Own[RawBinaryWriter],
                 buffer_size: int32 = DEFAULT_BUFFER_SIZE) -> None:
        # `_raw` is non-default-constructible, so it must be assigned before
        # any other statement (the buffer_size guard) runs.
        self._raw = Box(raw)
        self._parts = []
        self._pending = 0
        self._buffer_size = buffer_size
        self._closed = False
        if buffer_size <= 0:
            raise ValueError("buffer size must be strictly positive")

    def __del__(self) -> None:
        # CPython's finalizer closes (and so flushes) the writer and drops a
        # flush error; an exception escaping __del__ would end the program.
        try:
            self.close()
        except Exception:
            pass

    def _flush_buffer(self) -> None:
        if self._pending == 0:
            return
        data = b"".join(self._parts)
        self._parts = []
        self._pending = 0
        off = 0
        try:
            while off < len(data):
                off += self._raw.write(data[off:])
        finally:
            if off < len(data):
                self._parts.append(bytes(data[off:]))
                self._pending = len(data) - off

    def write(self, data: bytes) -> int32:
        if self._closed:
            raise ValueError("write to closed file")
        n = len(data)
        if self._pending + n <= self._buffer_size:
            if n > 0:
                self._parts.append(bytes(data))
                self._pending += n
            return n
        self._flush_buffer()
        off = 0
        while n - off > self._buffer_size:
            off += self._raw.write(data[off:])
        if off < n:
            self._parts.append(bytes(data[off:]))
            self._pending += n - off
        return n

    def flush(self) -> None:
        if self._closed:
            raise ValueError("flush of closed file")
        self._flush_buffer()

    @readonly
    def writable(self) -> bool:
        # CPython asks the raw stream, whose closed check has no period.
        if self._closed:
            raise ValueError("I/O operation on closed file")
        return True

    def fileno(self) -> int64:
        return self._raw.fileno()

    def close(self) -> None:
        if self._closed:
            return
        # The raw sink is closed even when the final flush fails; the flush
        # error is what propagates, as in CPython.
        try:
            self._flush_buffer()
        finally:
            self._closed = True
            self._parts = []
            self._pending = 0
            self._raw.close()

    @property
    def closed(self) -> bool:
        return self._closed

    def __enter__(self) -> "BufferedWriter":
        return self

    def __exit__(self, exc_type, exc_val, exc_tb) -> None:
        self.close()
