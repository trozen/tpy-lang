#pragma once
#include <cstdint>
#include <optional>
#include <span>
#include <string>
#include <string_view>
#include <type_traits>

namespace form {

template <class T>
int32_t kind(const T&) {
    if (std::is_same_v<T, std::string_view>) return 1;
    if (std::is_same_v<T, std::optional<std::string_view>>) return 2;
    return 0;
}

// A `const char[N]` picks `bool` over the view.
inline int32_t pick(bool) { return 0; }
inline int32_t pick(std::string_view) { return 1; }

// A `const char[N]` is a span with its terminator.
inline int32_t extent(std::span<const char> s) { return static_cast<int32_t>(s.size()); }

inline int32_t owned(const std::string& s) { return static_cast<int32_t>(s.size()); }

inline int32_t either(const std::string&) { return 1; }
inline int32_t either(int32_t) { return 2; }

// Takes the owned string itself: a view converts to none implicitly.
struct Text {
    int32_t operator+(const std::string& s) const { return owned(s); }
    bool has(const std::string& s) const { return s == "abc"; }
};

struct Box {
    template <class T> int32_t operator+(const T& s) const { return kind(s); }
    template <class T> int32_t operator[](const T& s) const { return kind(s); }
    bool has(bool) const { return false; }
    bool has(std::string_view) const { return true; }
    int32_t dropped = -1;
    void drop(bool) { dropped = 0; }
    void drop(std::string_view) { dropped = 1; }
};

}  // namespace form
