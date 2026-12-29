#pragma once
#include <stdlib.h>
#define MALLOC_CAP_INTERNAL 1
#define MALLOC_CAP_SPIRAM 2
#define MALLOC_CAP_8BIT 4
#define MALLOC_CAP_DMA 8
static inline void *heap_caps_malloc(size_t n, int caps) { (void)caps; return malloc(n); }
static inline void *heap_caps_calloc(size_t a, size_t b, int caps) { (void)caps; return calloc(a, b); }
static inline void heap_caps_free(void *p) { free(p); }
static inline size_t heap_caps_get_free_size(int caps) { (void)caps; return 200000; }
static inline size_t heap_caps_get_largest_free_block(int caps) { (void)caps; return 100000; }
