#pragma once
#include <cstdint>

struct Widget {
    int32_t n;
};

struct Point {
    int32_t x;
    int32_t y;
};

#ifdef __cplusplus
extern "C" {
#endif

extern struct Point g_pts[];
struct Widget *find_widget(int32_t k);
int32_t peek_widget(const struct Widget *w);
int32_t peek_widget_opt(const struct Widget *w);

#ifdef __cplusplus
}
#endif
