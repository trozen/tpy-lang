// `+` that may take over its left text: longer in place, also where the right one is a part of
// it, and never a value of another class than the text itself. Bytes that are stored where others
// were use the memory of those.
#include <array>
#include <cstdio>
#include <type_traits>

#include "tpy/tpy.hpp"

namespace {
int failures = 0;

void check(bool ok, const char* what) {
    if (!ok) {
        std::printf("FAIL: %s\n", what);
        ++failures;
    }
}

// A value of a derived class is more than its text.
struct Tagged : std::string {
    using std::string::string;
};
struct TaggedString : ::tpy::String {
    using ::tpy::String::String;
};
struct TaggedBytes : ::tpy::Bytes {
    using ::tpy::Bytes::Bytes;
};

::tpy::Bytes bytes(const char* s) {
    const std::string_view v = s;
    return ::tpy::Bytes(::tpy::BytesView(reinterpret_cast<const uint8_t*>(v.data()), v.size()));
}
}  // namespace

int main() {
    using ::tpy::bytes_concat;
    using ::tpy::str_concat;

    std::string s = "a text of more than fifteen bytes";
    s.reserve(200);
    const char* at = s.data();
    s = str_concat(std::move(s), "!");
    check(s.data() == at && s.ends_with("bytes!"), "a text is made longer in place");
    s.shrink_to_fit();
    const std::string twice = s + s.substr(2);
    check(str_concat(std::move(s), std::string_view(s).substr(2)) == twice, "a part of itself");
    const std::string kept = "kept, and longer than fifteen";
    check(str_concat(kept, "!") == kept + "!" && kept.size() == 29, "a constant text is copied");
    Tagged tagged = "tagged, and longer than fifteen";
    check(str_concat(std::move(tagged), "!").size() == tagged.size() + 1, "a derived class");
    // What `+` gives is a `str`, or a `String` where the left one is a `String`.
    TaggedString derived("derived, and longer than fifteen");
    static_assert(std::is_same_v<decltype(str_concat(derived, "b")), ::tpy::String>);
    static_assert(std::is_same_v<decltype(str_concat(std::move(derived), "b")), ::tpy::String>);
    check(str_concat(std::move(derived), "!").size() == derived.size() + 1, "derived from String");
    const ::tpy::String owned("a String of more than fifteen bytes");
    static_assert(std::is_same_v<decltype(str_concat("a", "b")), std::string>);
    static_assert(std::is_same_v<decltype(str_concat(kept, owned)), std::string>);
    static_assert(std::is_same_v<decltype(str_concat(s, s)), std::string>);
    static_assert(std::is_same_v<decltype(str_concat(std::move(s), "b")), std::string>);
    static_assert(std::is_same_v<decltype(str_concat(owned, "b")), ::tpy::String>);
    static_assert(std::is_same_v<decltype(str_concat(::tpy::String("a"), "b")), ::tpy::String>);
    check(str_concat(owned, "!") == std::string_view("a String of more than fifteen bytes!")
          && owned.size() == 35, "a constant String is copied");
    ::tpy::String longer = owned;
    longer.reserve(200);
    const char* there = longer.data();
    longer = str_concat(std::move(longer), "!");
    check(longer.data() == there && longer.size() == 36, "a String is made longer in place");

    ::tpy::Bytes b = bytes("some bytes");
    b.reserve(200);
    const uint8_t* start = b.data();
    b = bytes_concat(std::move(b), bytes("!"));
    check(b.data() == start && b == bytes("some bytes!"), "bytes are made longer in place");
    check(bytes_concat(std::move(b), ::tpy::BytesView(b)) == bytes("some bytes!some bytes!"),
          "bytes and themselves");
    b = bytes("abc");
    check(bytes_concat(std::move(b), ::tpy::BytesView(b).last(2)) == bytes("abcbc"),
          "bytes and a part of them");
    check(bytes_concat(::tpy::Bytes(), ::tpy::BytesView()).empty(), "nothing and nothing");
    TaggedBytes t;
    t.push_back('x');
    check(bytes_concat(std::move(t), bytes("y")) == bytes("xy") && t.size() == 1,
          "a class derived from bytes");

    ::tpy::Bytes to = bytes("bytes with room for a few others");
    const uint8_t* room = to.data();
    const ::tpy::Bytes shorter = bytes("shorter bytes");
    to = ::tpy::BytesView(shorter);
    check(to.data() == room && to == bytes("shorter bytes"), "bytes into the memory that is there");
    to = ::tpy::BytesView(to).last(5);
    // A vector may not be given a part of itself, though it often goes well.
    check(to == bytes("bytes") && to.data() != room, "a part of the same bytes");
    to = ::tpy::BytesView(to);
    check(to == bytes("bytes"), "all of the same bytes");
    to = ::tpy::BytesView();
    check(to.empty(), "no bytes");
    to = bytes("bytes of some length, and more");
    room = to.data();
    // An empty part, of the start and of the middle, is still a place in the target.
    to = ::tpy::BytesView(to).first(0);
    check(to.empty() && to.data() == room, "an empty part keeps the memory");
    to = bytes("bytes of some length, and more");
    room = to.data();
    to = ::tpy::BytesView(to).subspan(3, 0);
    check(to.empty() && to.data() == room, "an empty part of the middle");
    to = bytes("bytes of some length, and more");
    room = to.data();
    ::tpy::Bytes same = bytes_concat(std::move(to), ::tpy::BytesView(to).subspan(3, 0));
    check(same == bytes("bytes of some length, and more") && same.data() == room,
          "nothing added, by an empty part of itself");
    to = bytes("abcd");
    to = ::tpy::BytesView(to).first<2>();
    check(to == bytes("ab"), "a view of a fixed size");
    to = std::span<uint8_t, 1>(b.data(), 1);
    check(to == bytes("a"), "a span");
    ::tpy::Bytes other = bytes("others, longer than sixteen bytes");
    room = other.data();
    to = std::move(other);
    check(to.data() == room, "new bytes are taken over");
    other = to;
    check(other == to && other.data() != room, "other bytes are copied");
    to = {};
    check(to.empty(), "nothing in braces");
    TaggedBytes tagged_bytes;
    tagged_bytes.push_back('y');
    t = tagged_bytes;
    check(t == bytes("y"), "a derived class");
    to = t;
    check(to == bytes("y"), "bytes from a derived class");
    // An owning buffer, or a row that is no view, goes in only where that is said.
    static_assert(!std::is_assignable_v<::tpy::Bytes&, ::tpy::ByteArray>);
    static_assert(!std::is_assignable_v<::tpy::Bytes&, std::vector<uint8_t>>);
    static_assert(!std::is_assignable_v<::tpy::Bytes&, std::array<uint8_t, 2>>);
    static_assert(!std::is_assignable_v<::tpy::Bytes&, std::span<const char>>);
    return failures;
}
