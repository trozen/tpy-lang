#pragma once
#include <cstdint>
#include <optional>
#include <string>
#include <string_view>

// Each set pairs the variant under test with a `bool` one a bare literal
// would bind to: the result says which variant C++ picked.
namespace ls {
inline int32_t view(std::string_view v) { return static_cast<int32_t>(v.size()); }
inline int32_t view(bool) { return -1; }
inline int32_t own_str(std::string v) { return static_cast<int32_t>(v.size()); }
inline int32_t own_str(bool) { return -1; }
inline int32_t own_view(std::string_view v) { return static_cast<int32_t>(v.size()); }
inline int32_t own_view(bool) { return -1; }
inline int32_t own_opt(std::optional<std::string> v) { return v ? static_cast<int32_t>(v->size()) : 0; }
inline int32_t own_opt(bool) { return -1; }
inline int32_t own_opt_view(std::optional<std::string_view> v) { return v ? static_cast<int32_t>(v->size()) : 0; }
inline int32_t own_opt_view(bool) { return -1; }
inline int32_t opt_str(std::optional<std::string_view> v) { return v ? static_cast<int32_t>(v->size()) : 0; }
inline int32_t opt_str(bool) { return -1; }
inline int32_t opt_float(std::optional<double> v) { return v ? static_cast<int32_t>(*v * 10) : 0; }
inline int32_t opt_float(bool) { return -1; }

struct NK {
    std::string name;
    int16_t n;
    NK(std::string_view name_, int16_t n_) : name(name_), n(n_) {}
    bool operator<(std::string_view s) const { return name < s; }
    bool operator<(bool) const { return false; }
    bool operator>(std::string_view s) const { return name > s; }
    bool operator>(bool) const { return false; }
    bool operator<=(int16_t v) const { return n <= v; }
    bool operator<=(bool) const { return false; }
    bool operator>=(int16_t v) const { return n >= v; }
    bool operator>=(bool) const { return false; }
};

struct NS {
    std::string name;
    explicit NS(std::string_view name_) : name(name_) {}
    bool operator<(std::string_view s) const { return name < s; }
    bool operator<(bool) const { return false; }
    bool operator>(std::string_view s) const { return name > s; }
    bool operator>(bool) const { return false; }
};

struct NOS {
    std::string name;
    explicit NOS(std::string_view name_) : name(name_) {}
    bool operator<(std::string s) const { return name < s; }
    bool operator<(bool) const { return false; }
    bool operator>(std::string s) const { return name > s; }
    bool operator>(bool) const { return false; }
};

struct NOV {
    std::string name;
    explicit NOV(std::string_view name_) : name(name_) {}
    bool operator<(std::optional<std::string_view> s) const { return s && name < *s; }
    bool operator<(bool) const { return false; }
    bool operator>(std::optional<std::string_view> s) const { return s && name > *s; }
    bool operator>(bool) const { return false; }
};

struct NO {
    std::string name;
    explicit NO(std::string_view name_) : name(name_) {}
    bool operator<(std::string_view s) const { return name < s; }
    bool operator<(bool) const { return false; }
    bool operator>(std::string_view s) const { return name > s; }
    bool operator>(bool) const { return false; }
};
}  // namespace ls
// Overload sets C++ resolves again: a `const char*` converts to `bool`
// ahead of `std::string_view`, so only a pinned literal reaches the view.
struct PinCtor : ::tpy::Exception {
    int32_t n;
    explicit PinCtor(std::string_view) : n(1) {}
    explicit PinCtor(bool) : n(2) {}
};
inline int32_t pin_f(std::string_view) { return 1; }
inline int32_t pin_f(bool) { return 2; }
struct PinM {
    int32_t g(std::string_view) { return 1; }
    int32_t g(bool) { return 2; }
};
struct PinOne {
    int32_t n;
    explicit PinOne(std::string_view s) : n(static_cast<int32_t>(s.size())) {}
};
inline int32_t pin_len(std::string_view s) { return static_cast<int32_t>(s.size()); }
inline int32_t pin_flag(bool b) { return b ? 7 : 8; }

