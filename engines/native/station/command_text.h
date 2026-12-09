#pragma once
#include <stddef.h>

static inline size_t normalize_command(const unsigned char *text, size_t length, unsigned char normalized[1025]) {
    size_t used = 0;
    int space = 1;
    for (size_t i = 0; i < length;) {
        unsigned int c = text[i++];
        if (c >= 0xc2 && c <= 0xdf && i < length && (text[i] & 0xc0) == 0x80)
            c = ((c & 31) << 6) | (text[i++] & 63);
        else if (c >= 128) return 0;
        if (c >= 0x410 && c <= 0x42f) c += 32;
        if (c == 0x401 || c == 0x451) c = 0x435;
        if (c >= 0x430 && c <= 0x44f) {
            if (used > 1025 - 3) return 0;
            normalized[used++] = 0xc0 | (c >> 6);
            normalized[used++] = 0x80 | (c & 63);
            space = 0;
        } else if ((c>='a'&&c<='z')||(c>='A'&&c<='Z')||(c>='0'&&c<='9')) {
            if(used>=1025-1)return 0;
            normalized[used++]=(c>='A'&&c<='Z')?c+32:c;space=0;
        } else if (!space && used < 1025 - 1) {
            normalized[used++] = ' '; space = 1;
        }
    }
    if (space && used) --used;
    normalized[used] = 0;
    return used;
}
