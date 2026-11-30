#pragma once
// Records whose `const` member deletes their assignment.
struct FixedRef {
    const int n = 0;
    FixedRef() = default;
    explicit FixedRef(int n) : n(n) {}
};
struct FixedVal {
    const int n = 0;
    FixedVal() = default;
    explicit FixedVal(int n) : n(n) {}
};
