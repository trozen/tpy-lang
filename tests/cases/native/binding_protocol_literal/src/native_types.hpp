#pragma once
#include <cstdint>
#include <iterator>
#include <string_view>

// Each reader answers the C++ size of what it is handed: a raw `"xx"`
// (a `const char[3]`) would say 3 where Python's len says 2.
template <class T> inline int32_t ext_len(const T& x) { return static_cast<int32_t>(std::size(x)); }
template <class T> inline int32_t ext_len_ro(const T& x) { return static_cast<int32_t>(std::size(x)); }

struct Reader {
    int32_t n = 0;
    template <class T> void __delitem__(const T& x) { n = static_cast<int32_t>(std::size(x)); }
    template <class T> int32_t read(const T& x) const { return static_cast<int32_t>(std::size(x)); }
    template <class T> int32_t read_mut(const T& x) { return static_cast<int32_t>(std::size(x)); }
    template <class T> int32_t __getitem__(const T& x) const { return static_cast<int32_t>(std::size(x)); }
};
struct Bag {
    template <class T> bool __contains__(const T& x) const { return std::size(x) == 2; }
};
struct BagMut {
    template <class T> bool __contains__(const T& x) { return std::size(x) == 2; }
};
struct ViewReader {
    int32_t read(std::string_view x) const { return static_cast<int32_t>(x.size()); }
};
struct NamedBag {
    template <class T> bool has(const T& x) const { return std::size(x) == 2; }
};
struct RwBag {
    template <class T> bool __contains__(const T& x) { return std::size(x) == 2; }
};
struct EqBag {
    template <class T> bool operator==(const T& x) const { return std::size(x) == 2; }
};
struct FreeBag {
    int32_t n = 0;
};
template <class T> inline bool free_has(const FreeBag&, const T& x) { return std::size(x) == 2; }
template <class T> inline void free_del(FreeBag& b, const T& x) { b.n = static_cast<int32_t>(std::size(x)); }
