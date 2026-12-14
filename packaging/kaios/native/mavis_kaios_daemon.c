/*
 * MAVIS Standalone On-Device Studio Daemon for KaiOS 2.5 & 3.x (Gonk Linux / ARMv7 / ARM64)
 *
 * Designed for severely RAM-constrained flip phones (256 MB - 512 MB RAM):
 *   - Pure C11 loopback HTTP daemon (< 2 MB RSS)
 *   - Strictly sequential 1-stage-at-a-time pipeline (fork + wait4) so every
 *     stage releases 100% of its memory before the next stage launches
 *   - Built-in 5x7 bitmap font 9:16 vertical slide keyframe renderer (< 1.5 MB RAM)
 *   - Built-in WAV duration parser + fallback cadence audio synth
 *   - Single-thread stillimage-tuned FFmpeg MP4 muxing (~40-65 MB peak RSS)
 *   - Optional on-device llama-cli (SmolLM2-135M / Qwen2.5-0.5B --mmap) with
 *     hard /proc/meminfo safety guard and deterministic scripture-anchored fallback
 *   - Hardware-locked Device Code (SHA-256) + persistent MAV1 license activation
 */

#ifndef _POSIX_C_SOURCE
#define _POSIX_C_SOURCE 200809L
#endif
#ifndef _DEFAULT_SOURCE
#define _DEFAULT_SOURCE
#endif

#include <arpa/inet.h>
#include <ctype.h>
#include <dirent.h>
#include <errno.h>
#include <fcntl.h>
#include <math.h>
#include <netinet/in.h>
#include <pthread.h>
#include <signal.h>
#include <stdbool.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <strings.h>
#include <sys/resource.h>
#include <sys/socket.h>
#include <sys/stat.h>
#include <sys/statvfs.h>
#include <sys/time.h>
#include <sys/types.h>
#include <sys/wait.h>
#include <time.h>
#include <unistd.h>

#define MAVIS_VERSION "0.3.1-kaios"
#define MAX_PATH_LEN 512
#define MAX_REQ_BYTES 65536
#define MAX_SCRIPT_BYTES 8192
#define MAX_SLIDES 10

/* ==================== Verified Embedded Scripture (KJV) ==================== */
static const char *SCRIPTURE_REFS[3] = {
    "Psalm 127:1",
    "John 1:5",
    "Colossians 3:23"
};
static const char *SCRIPTURE_TEXTS[3] = {
    "Except the LORD build the house, they labour in vain that build it: except the LORD keep the city, the watchman waketh but in vain.",
    "And the light shineth in darkness; and the darkness comprehended it not.",
    "And whatsoever ye do, do it heartily, as to the Lord, and not unto men;"
};

/* ==================== Minimal FIPS 180-4 SHA-256 ==================== */
typedef struct {
    uint32_t state[8];
    uint64_t bitlen;
    uint8_t data[64];
    size_t datalen;
} sha256_ctx;

static const uint32_t SHA256_K[64] = {
    0x428a2f98,0x71374491,0xb5c0fbcf,0xe9b5dba5,0x3956c25b,0x59f111f1,0x923f82a4,0xab1c5ed5,
    0xd807aa98,0x12835b01,0x243185be,0x550c7dc3,0x72be5d74,0x80deb1fe,0x9bdc06a7,0xc19bf174,
    0xe49b69c1,0xefbe4786,0x0fc19dc6,0x240ca1cc,0x2de92c6f,0x4a7484aa,0x5cb0a9dc,0x76f988da,
    0x983e5152,0xa831c66d,0xb00327c8,0xbf597fc7,0xc6e00bf3,0xd5a79147,0x06ca6351,0x14292967,
    0x27b70a85,0x2e1b2138,0x4d2c6dfc,0x53380d13,0x650a7354,0x766a0abb,0x81c2c92e,0x92722c85,
    0xa2bfe8a1,0xa81a664b,0xc24b8b70,0xc76c51a3,0xd192e819,0xd6990624,0xf40e3585,0x106aa070,
    0x19a4c116,0x1e376c08,0x2748774c,0x34b0bcb5,0x391c0cb3,0x4ed8aa4a,0x5b9cca4f,0x682e6ff3,
    0x748f82ee,0x78a5636f,0x84c87814,0x8cc70208,0x90befffa,0xa4506ceb,0xbef9a3f7,0xc67178f2
};

static inline uint32_t rotr32(uint32_t x, unsigned n) { return (x >> n) | (x << (32 - n)); }

static void sha256_transform(sha256_ctx *ctx, const uint8_t data[64]) {
    uint32_t m[64];
    for (int i = 0; i < 16; ++i) {
        m[i] = ((uint32_t)data[i*4] << 24) | ((uint32_t)data[i*4+1] << 16) |
               ((uint32_t)data[i*4+2] << 8) | ((uint32_t)data[i*4+3]);
    }
    for (int i = 16; i < 64; ++i) {
        uint32_t s0 = rotr32(m[i-15], 7) ^ rotr32(m[i-15], 18) ^ (m[i-15] >> 3);
        uint32_t s1 = rotr32(m[i-2], 17) ^ rotr32(m[i-2], 19) ^ (m[i-2] >> 10);
        m[i] = m[i-16] + s0 + m[i-7] + s1;
    }
    uint32_t a=ctx->state[0], b=ctx->state[1], c=ctx->state[2], d=ctx->state[3];
    uint32_t e=ctx->state[4], f=ctx->state[5], g=ctx->state[6], h=ctx->state[7];
    for (int i = 0; i < 64; ++i) {
        uint32_t S1 = rotr32(e, 6) ^ rotr32(e, 11) ^ rotr32(e, 25);
        uint32_t ch = (e & f) ^ ((~e) & g);
        uint32_t t1 = h + S1 + ch + SHA256_K[i] + m[i];
        uint32_t S0 = rotr32(a, 2) ^ rotr32(a, 13) ^ rotr32(a, 22);
        uint32_t maj = (a & b) ^ (a & c) ^ (b & c);
        uint32_t t2 = S0 + maj;
        h = g; g = f; f = e; e = d + t1;
        d = c; c = b; b = a; a = t1 + t2;
    }
    ctx->state[0]+=a; ctx->state[1]+=b; ctx->state[2]+=c; ctx->state[3]+=d;
    ctx->state[4]+=e; ctx->state[5]+=f; ctx->state[6]+=g; ctx->state[7]+=h;
}

static void sha256_init(sha256_ctx *ctx) {
    ctx->datalen = 0; ctx->bitlen = 0;
    ctx->state[0]=0x6a09e667; ctx->state[1]=0xbb67ae85; ctx->state[2]=0x3c6ef372; ctx->state[3]=0xa54ff53a;
    ctx->state[4]=0x510e527f; ctx->state[5]=0x9b05688c; ctx->state[6]=0x1f83d9ab; ctx->state[7]=0x5be0cd19;
}

static void sha256_update(sha256_ctx *ctx, const uint8_t *data, size_t len) {
    for (size_t i = 0; i < len; ++i) {
        ctx->data[ctx->datalen++] = data[i];
        if (ctx->datalen == 64) {
            sha256_transform(ctx, ctx->data);
            ctx->bitlen += 512;
            ctx->datalen = 0;
        }
    }
}

static void sha256_final_hex(sha256_ctx *ctx, char out_hex[65]) {
    size_t i = ctx->datalen;
    if (i < 56) {
        ctx->data[i++] = 0x80;
        while (i < 56) ctx->data[i++] = 0x00;
    } else {
        ctx->data[i++] = 0x80;
        while (i < 64) ctx->data[i++] = 0x00;
        sha256_transform(ctx, ctx->data);
        memset(ctx->data, 0, 56);
    }
    ctx->bitlen += (uint64_t)ctx->datalen * 8;
    for (int j = 0; j < 8; ++j) {
        ctx->data[63 - j] = (uint8_t)((ctx->bitlen >> (j * 8)) & 0xff);
    }
    sha256_transform(ctx, ctx->data);
    static const char hex[] = "0123456789abcdef";
    for (int j = 0; j < 8; ++j) {
        for (int b = 3; b >= 0; --b) {
            uint8_t v = (uint8_t)((ctx->state[j] >> (b * 8)) & 0xff);
            *out_hex++ = hex[v >> 4];
            *out_hex++ = hex[v & 0x0f];
        }
    }
    *out_hex = '\0';
}

/* ==================== Compact 5x7 ASCII Font (32..95, lowercase mapped) ==================== */
/* Each glyph is 5 columns (LSB=top row .. bit6=bottom row). */
static const uint8_t FONT5X7[64][5] = {
    {0x00,0x00,0x00,0x00,0x00}, /* ' ' */
    {0x00,0x00,0x5f,0x00,0x00}, /* '!' */
    {0x00,0x07,0x00,0x07,0x00}, /* '"' */
    {0x14,0x7f,0x14,0x7f,0x14}, /* '#' */
    {0x24,0x2a,0x7f,0x2a,0x12}, /* '$' */
    {0x23,0x13,0x08,0x64,0x62}, /* '%' */
    {0x36,0x49,0x55,0x22,0x50}, /* '&' */
    {0x00,0x05,0x03,0x00,0x00}, /* '\'' */
    {0x00,0x1c,0x22,0x41,0x00}, /* '(' */
    {0x00,0x41,0x22,0x1c,0x00}, /* ')' */
    {0x14,0x08,0x3e,0x08,0x14}, /* '*' */
    {0x08,0x08,0x3e,0x08,0x08}, /* '+' */
    {0x00,0x50,0x30,0x00,0x00}, /* ',' */
    {0x08,0x08,0x08,0x08,0x08}, /* '-' */
    {0x00,0x60,0x60,0x00,0x00}, /* '.' */
    {0x20,0x10,0x08,0x04,0x02}, /* '/' */
    {0x3e,0x51,0x49,0x45,0x3e}, /* '0' */
    {0x00,0x42,0x7f,0x40,0x00}, /* '1' */
    {0x42,0x61,0x51,0x49,0x46}, /* '2' */
    {0x21,0x41,0x45,0x4b,0x31}, /* '3' */
    {0x18,0x14,0x12,0x7f,0x10}, /* '4' */
    {0x27,0x45,0x45,0x45,0x39}, /* '5' */
    {0x3c,0x4a,0x49,0x49,0x30}, /* '6' */
    {0x01,0x71,0x09,0x05,0x03}, /* '7' */
    {0x36,0x49,0x49,0x49,0x36}, /* '8' */
    {0x06,0x49,0x49,0x29,0x1e}, /* '9' */
    {0x00,0x36,0x36,0x00,0x00}, /* ':' */
    {0x00,0x56,0x36,0x00,0x00}, /* ';' */
    {0x08,0x14,0x22,0x41,0x00}, /* '<' */
    {0x14,0x14,0x14,0x14,0x14}, /* '=' */
    {0x00,0x41,0x22,0x14,0x08}, /* '>' */
    {0x02,0x01,0x51,0x09,0x06}, /* '?' */
    {0x32,0x49,0x79,0x41,0x3e}, /* '@' */
    {0x7e,0x11,0x11,0x11,0x7e}, /* 'A' */
    {0x7f,0x49,0x49,0x49,0x36}, /* 'B' */
    {0x3e,0x41,0x41,0x41,0x22}, /* 'C' */
    {0x7f,0x41,0x41,0x22,0x1c}, /* 'D' */
    {0x7f,0x49,0x49,0x49,0x41}, /* 'E' */
    {0x7f,0x09,0x09,0x09,0x01}, /* 'F' */
    {0x3e,0x41,0x49,0x49,0x7a}, /* 'G' */
    {0x7f,0x08,0x08,0x08,0x7f}, /* 'H' */
    {0x00,0x41,0x7f,0x41,0x00}, /* 'I' */
    {0x20,0x40,0x41,0x3f,0x01}, /* 'J' */
    {0x7f,0x08,0x14,0x22,0x41}, /* 'K' */
    {0x7f,0x40,0x40,0x40,0x40}, /* 'L' */
    {0x7f,0x02,0x0c,0x02,0x7f}, /* 'M' */
    {0x7f,0x04,0x08,0x10,0x7f}, /* 'N' */
    {0x3e,0x41,0x41,0x41,0x3e}, /* 'O' */
    {0x7f,0x09,0x09,0x09,0x06}, /* 'P' */
    {0x3e,0x41,0x51,0x21,0x5e}, /* 'Q' */
    {0x7f,0x09,0x19,0x29,0x46}, /* 'R' */
    {0x46,0x49,0x49,0x49,0x31}, /* 'S' */
    {0x01,0x01,0x7f,0x01,0x01}, /* 'T' */
    {0x3f,0x40,0x40,0x40,0x3f}, /* 'U' */
    {0x1f,0x20,0x40,0x20,0x1f}, /* 'V' */
    {0x3f,0x40,0x38,0x40,0x3f}, /* 'W' */
    {0x63,0x14,0x08,0x14,0x63}, /* 'X' */
    {0x07,0x08,0x70,0x08,0x07}, /* 'Y' */
    {0x61,0x51,0x49,0x45,0x43}, /* 'Z' */
    {0x00,0x7f,0x41,0x41,0x00}, /* '[' */
    {0x02,0x04,0x08,0x10,0x20}, /* '\\' */
    {0x00,0x41,0x41,0x7f,0x00}, /* ']' */
    {0x04,0x02,0x01,0x02,0x04}, /* '^' */
    {0x40,0x40,0x40,0x40,0x40}  /* '_' */
};

/* ==================== Global Runtime State ==================== */
typedef struct {
    char job_id[48];
    char topic[256];
    char custom_script[MAX_SCRIPT_BYTES];
    char profile[32]; /* "360p" or "480p" */
    char stage[32];   /* queued, script, voice, slides, encode, ready, error */
    char message[256];
    char engine_script[64];
    char engine_voice[64];
    char engine_video[64];
    int width;
    int height;
    int fps;
    int slide_count;
    double duration_sec;
    long peak_rss_kb;
    long elapsed_ms;
    bool ready;
    bool failed;
} JobState;

static char G_DATA_DIR[MAX_PATH_LEN] = "/data/local/mavis/data";
static char G_BIN_DIR[MAX_PATH_LEN] = "/data/local/mavis/bin";
static char G_MODELS_DIR[MAX_PATH_LEN] = "/sdcard/mavis/models";
static int G_PORT = 8765;
static bool G_ALLOW_UNLICENSED = false;
static char G_DEVICE_CODE[65] = {0};

static pthread_mutex_t G_LOCK = PTHREAD_MUTEX_INITIALIZER;
static pthread_cond_t G_JOB_COND = PTHREAD_COND_INITIALIZER;
static bool G_HAS_PENDING_JOB = false;
static bool G_JOB_RUNNING = false;
static JobState G_ACTIVE_JOB;
static JobState G_PENDING_JOB;
static int G_VIDEOS_PER_DAY = 1;
static char G_SCHED_TOPIC[256] = "Daily Reflection";
static volatile sig_atomic_t G_RUNNING = 1;

static void handle_sig(int sig) { (void)sig; G_RUNNING = 0; }

/* ==================== Utility Helpers ==================== */
static void mkdir_p(const char *path) {
    char tmp[MAX_PATH_LEN];
    snprintf(tmp, sizeof(tmp), "%s", path);
    for (char *p = tmp + 1; *p; ++p) {
        if (*p == '/') {
            *p = '\0';
            mkdir(tmp, 0755);
            *p = '/';
        }
    }
    mkdir(tmp, 0755);
}

static bool file_exists(const char *p) {
    struct stat st;
    return p && *p && stat(p, &st) == 0 && S_ISREG(st.st_mode);
}

static bool exec_exists(const char *p) {
    return file_exists(p) && access(p, X_OK) == 0;
}

static bool find_binary(const char *env_var, const char *name, char out[MAX_PATH_LEN]) {
    const char *env = env_var ? getenv(env_var) : NULL;
    if (env && exec_exists(env)) {
        snprintf(out, MAX_PATH_LEN, "%s", env);
        return true;
    }
    char cand[MAX_PATH_LEN];
    snprintf(cand, sizeof(cand), "%s/%s", G_BIN_DIR, name);
    if (exec_exists(cand)) {
        snprintf(out, MAX_PATH_LEN, "%s", cand);
        return true;
    }
    const char *dirs[] = {"/data/local/mavis/bin", "/usr/bin", "/usr/local/bin", "/system/bin", "/bin", NULL};
    for (int i = 0; dirs[i]; ++i) {
        snprintf(cand, sizeof(cand), "%s/%s", dirs[i], name);
        if (exec_exists(cand)) {
            snprintf(out, MAX_PATH_LEN, "%s", cand);
            return true;
        }
    }
    out[0] = '\0';
    return false;
}

static bool find_gguf_model(char out[MAX_PATH_LEN]) {
    const char *env = getenv("MAVIS_KAIOS_MODEL");
    if (env && file_exists(env)) {
        snprintf(out, MAX_PATH_LEN, "%s", env);
        return true;
    }
    const char *dirs[3];
    char local_models[MAX_PATH_LEN];
    snprintf(local_models, sizeof(local_models), "%s/models", G_DATA_DIR);
    dirs[0] = G_MODELS_DIR;
    dirs[1] = local_models;
    dirs[2] = NULL;
    for (int i = 0; dirs[i]; ++i) {
        DIR *d = opendir(dirs[i]);
        if (!d) continue;
        struct dirent *ent;
        while ((ent = readdir(d)) != NULL) {
            size_t len = strlen(ent->d_name);
            if (len > 5 && strcasecmp(ent->d_name + len - 5, ".gguf") == 0) {
                snprintf(out, MAX_PATH_LEN, "%s/%s", dirs[i], ent->d_name);
                closedir(d);
                return true;
            }
        }
        closedir(d);
    }
    out[0] = '\0';
    return false;
}

static void read_meminfo_mb(long *total_mb, long *avail_mb) {
    *total_mb = 0; *avail_mb = 0;
    long free_kb = 0, buffers_kb = 0, cached_kb = 0, avail_kb = -1, total_kb = 0;
    FILE *f = fopen("/proc/meminfo", "r");
    if (!f) return;
    char line[256];
    while (fgets(line, sizeof(line), f)) {
        long val = 0;
        if (sscanf(line, "MemTotal: %ld kB", &val) == 1) total_kb = val;
        else if (sscanf(line, "MemAvailable: %ld kB", &val) == 1) avail_kb = val;
        else if (sscanf(line, "MemFree: %ld kB", &val) == 1) free_kb = val;
        else if (sscanf(line, "Buffers: %ld kB", &val) == 1) buffers_kb = val;
        else if (sscanf(line, "Cached: %ld kB", &val) == 1) cached_kb = val;
    }
    fclose(f);
    if (avail_kb < 0) avail_kb = free_kb + buffers_kb + cached_kb;
    *total_mb = total_kb / 1024;
    *avail_mb = avail_kb / 1024;
}

static long read_self_rss_kb(void) {
    FILE *f = fopen("/proc/self/status", "r");
    if (!f) return 0;
    char line[256];
    long rss = 0;
    while (fgets(line, sizeof(line), f)) {
        if (sscanf(line, "VmRSS: %ld kB", &rss) == 1) break;
    }
    fclose(f);
    return rss;
}

static long storage_free_mb(const char *path) {
    struct statvfs vfs;
    if (statvfs(path, &vfs) != 0) return 0;
    return (long)(((uint64_t)vfs.f_bavail * (uint64_t)vfs.f_frsize) / (1024ULL * 1024ULL));
}

static void json_escape(const char *src, char *dst, size_t dst_size) {
    size_t o = 0;
    for (size_t i = 0; src && src[i] && o + 6 < dst_size; ++i) {
        unsigned char c = (unsigned char)src[i];
        if (c == '"' || c == '\\') { dst[o++] = '\\'; dst[o++] = (char)c; }
        else if (c == '\n') { dst[o++] = '\\'; dst[o++] = 'n'; }
        else if (c == '\r') { dst[o++] = '\\'; dst[o++] = 'r'; }
        else if (c == '\t') { dst[o++] = '\\'; dst[o++] = 't'; }
        else if (c < 32) { continue; }
        else { dst[o++] = (char)c; }
    }
    dst[o] = '\0';
}

/* Minimal JSON string field extractor: finds "key":"value" */
static bool json_get_string(const char *json, const char *key, char *out, size_t out_size) {
    char pat[128];
    snprintf(pat, sizeof(pat), "\"%s\"", key);
    const char *p = strstr(json, pat);
    if (!p) return false;
    p += strlen(pat);
    while (*p && (*p == ' ' || *p == '\t' || *p == ':' || *p == '\r' || *p == '\n')) p++;
    if (*p != '"') return false;
    p++;
    size_t o = 0;
    while (*p && *p != '"' && o + 1 < out_size) {
        if (*p == '\\' && p[1]) {
            p++;
            if (*p == 'n') out[o++] = '\n';
            else if (*p == 't') out[o++] = '\t';
            else if (*p == 'r') out[o++] = '\r';
            else out[o++] = *p;
            p++;
        } else {
            out[o++] = *p++;
        }
    }
    out[o] = '\0';
    return true;
}

static bool json_get_int(const char *json, const char *key, int *out) {
    char pat[128];
    snprintf(pat, sizeof(pat), "\"%s\"", key);
    const char *p = strstr(json, pat);
    if (!p) return false;
    p += strlen(pat);
    while (*p && (*p == ' ' || *p == '\t' || *p == ':')) p++;
    if (!*p || (!isdigit((unsigned char)*p) && *p != '-')) return false;
    *out = atoi(p);
    return true;
}

static void compute_device_code(void) {
    sha256_ctx ctx;
    sha256_init(&ctx);
    const char *prefix = "mavis-kaios-v1:";
    sha256_update(&ctx, (const uint8_t *)prefix, strlen(prefix));

    FILE *f = fopen("/proc/cpuinfo", "r");
    if (f) {
        char line[256];
        while (fgets(line, sizeof(line), f)) {
            if (strncmp(line, "Serial", 6) == 0 || strncmp(line, "Hardware", 8) == 0 ||
                strncmp(line, "model name", 10) == 0) {
                sha256_update(&ctx, (const uint8_t *)line, strlen(line));
            }
        }
        fclose(f);
    }

    char salt_path[MAX_PATH_LEN];
    snprintf(salt_path, sizeof(salt_path), "%s/device_salt", G_DATA_DIR);
    char salt[65] = {0};
    FILE *sf = fopen(salt_path, "r");
    if (sf) {
        if (fgets(salt, sizeof(salt), sf)) {
            sha256_update(&ctx, (const uint8_t *)salt, strlen(salt));
        }
        fclose(sf);
    } else {
        uint8_t rnd[16];
        int fd = open("/dev/urandom", O_RDONLY);
        if (fd >= 0) {
            ssize_t n = read(fd, rnd, sizeof(rnd));
            (void)n;
            close(fd);
        } else {
            srand((unsigned)time(NULL) ^ (unsigned)getpid());
            for (int i = 0; i < 16; ++i) rnd[i] = (uint8_t)(rand() & 0xff);
        }
        static const char hex[] = "0123456789abcdef";
        for (int i = 0; i < 16; ++i) {
            salt[i*2] = hex[rnd[i] >> 4];
            salt[i*2+1] = hex[rnd[i] & 0x0f];
        }
        salt[32] = '\0';
        sf = fopen(salt_path, "w");
        if (sf) { fputs(salt, sf); fclose(sf); }
        sha256_update(&ctx, (const uint8_t *)salt, strlen(salt));
    }
    sha256_final_hex(&ctx, G_DEVICE_CODE);
}

static bool is_activated(void) {
    if (G_ALLOW_UNLICENSED) return true;
    char p[MAX_PATH_LEN];
    snprintf(p, sizeof(p), "%s/activation.json", G_DATA_DIR);
    return file_exists(p);
}

/* ==================== Child Process Runner with Exact Peak RSS ==================== */
static int run_child_process(char *const argv[], const char *stdout_file, long *child_peak_rss_kb) {
    pid_t pid = fork();
    if (pid < 0) return -1;
    if (pid == 0) {
        if (stdout_file) {
            int fd = open(stdout_file, O_WRONLY | O_CREAT | O_TRUNC, 0644);
            if (fd >= 0) {
                dup2(fd, STDOUT_FILENO);
                close(fd);
            }
        }
        int devnull = open("/dev/null", O_RDONLY);
        if (devnull >= 0) { dup2(devnull, STDIN_FILENO); close(devnull); }
        execv(argv[0], argv);
        _exit(127);
    }
    int status = 0;
    struct rusage ru;
    memset(&ru, 0, sizeof(ru));
    if (wait4(pid, &status, 0, &ru) < 0) return -1;
    if (child_peak_rss_kb) {
        /* Linux ru_maxrss is in kilobytes */
        *child_peak_rss_kb = ru.ru_maxrss;
    }
    if (WIFEXITED(status)) return WEXITSTATUS(status);
    return -2;
}

/* ==================== Built-in 9:16 Slide Keyframe Renderer (< 1.5 MB RAM) ==================== */
static void put_px(uint8_t *fb, int w, int h, int x, int y, uint8_t r, uint8_t g, uint8_t b) {
    if (x < 0 || y < 0 || x >= w || y >= h) return;
    size_t idx = ((size_t)y * (size_t)w + (size_t)x) * 3;
    fb[idx] = r; fb[idx+1] = g; fb[idx+2] = b;
}

static void fill_rect(uint8_t *fb, int w, int h, int x0, int y0, int rw, int rh, uint8_t r, uint8_t g, uint8_t b) {
    for (int y = y0; y < y0 + rh; ++y) {
        if (y < 0 || y >= h) continue;
        for (int x = x0; x < x0 + rw; ++x) {
            if (x < 0 || x >= w) continue;
            put_px(fb, w, h, x, y, r, g, b);
        }
    }
}

static void draw_char(uint8_t *fb, int w, int h, int x0, int y0, char ch, int scale, uint8_t r, uint8_t g, uint8_t b) {
    unsigned char uc = (unsigned char)ch;
    if (uc >= 'a' && uc <= 'z') uc = (unsigned char)(uc - 'a' + 'A');
    if (uc < 32 || uc > 95) uc = ' ';
    const uint8_t *glyph = FONT5X7[uc - 32];
    for (int col = 0; col < 5; ++col) {
        uint8_t bits = glyph[col];
        for (int row = 0; row < 7; ++row) {
            if (bits & (1u << row)) {
                fill_rect(fb, w, h, x0 + col * scale, y0 + row * scale, scale, scale, r, g, b);
            }
        }
    }
}

static int draw_wrapped_text(
    uint8_t *fb, int w, int h,
    int x0, int y0, int max_w, int max_y,
    const char *text, int scale,
    uint8_t r, uint8_t g, uint8_t b
) {
    int char_w = 6 * scale;
    int line_h = 10 * scale;
    int max_cols = max_w / char_w;
    if (max_cols < 8) max_cols = 8;

    int cy = y0;
    const char *p = text;
    while (*p && cy + 7 * scale <= max_y) {
        while (*p == ' ' || *p == '\t' || *p == '\r') p++;
        if (!*p) break;
        if (*p == '\n') { cy += line_h; p++; continue; }

        int len = 0;
        int last_space = -1;
        while (p[len] && p[len] != '\n' && len < max_cols) {
            if (p[len] == ' ') last_space = len;
            len++;
        }
        if (p[len] && p[len] != '\n' && p[len] != ' ' && last_space > 0) {
            len = last_space;
        }

        int cx = x0;
        for (int i = 0; i < len; ++i) {
            draw_char(fb, w, h, cx, cy, p[i], scale, r, g, b);
            cx += char_w;
        }
        p += len;
        if (*p == '\n') p++;
        cy += line_h;
    }
    return cy;
}

static bool write_ppm(const char *path, const uint8_t *fb, int w, int h) {
    FILE *f = fopen(path, "wb");
    if (!f) return false;
    fprintf(f, "P6\n%d %d\n255\n", w, h);
    size_t bytes = (size_t)w * (size_t)h * 3;
    bool ok = fwrite(fb, 1, bytes, f) == bytes;
    fclose(f);
    return ok;
}

/* ==================== Built-in WAV Cadence Synth & RIFF Duration Parser ==================== */
static double read_wav_duration_sec(const char *wav_path) {
    FILE *f = fopen(wav_path, "rb");
    if (!f) return 0.0;
    uint8_t hdr[44];
    if (fread(hdr, 1, 44, f) != 44) { fclose(f); return 0.0; }
    struct stat st;
    stat(wav_path, &st);
    fclose(f);
    if (memcmp(hdr, "RIFF", 4) != 0 || memcmp(hdr + 8, "WAVE", 4) != 0) return 0.0;
    uint32_t byte_rate = (uint32_t)hdr[28] | ((uint32_t)hdr[29] << 8) |
                         ((uint32_t)hdr[30] << 16) | ((uint32_t)hdr[31] << 24);
    if (byte_rate == 0) return 0.0;
    long data_bytes = (long)st.st_size - 44;
    if (data_bytes <= 0) return 0.0;
    return (double)data_bytes / (double)byte_rate;
}

static bool synth_fallback_wav(const char *wav_path, double duration_sec) {
    const uint32_t sample_rate = 16000;
    if (duration_sec < 8.0) duration_sec = 8.0;
    if (duration_sec > 45.0) duration_sec = 45.0;
    uint32_t num_samples = (uint32_t)(duration_sec * (double)sample_rate);
    uint32_t data_bytes = num_samples * 2;
    uint32_t riff_size = 36 + data_bytes;

    FILE *f = fopen(wav_path, "wb");
    if (!f) return false;

    uint8_t hdr[44];
    memcpy(hdr, "RIFF", 4);
    hdr[4] = riff_size & 0xff; hdr[5] = (riff_size >> 8) & 0xff;
    hdr[6] = (riff_size >> 16) & 0xff; hdr[7] = (riff_size >> 24) & 0xff;
    memcpy(hdr + 8, "WAVEfmt ", 8);
    hdr[16]=16; hdr[17]=0; hdr[18]=0; hdr[19]=0; /* PCM chunk size */
    hdr[20]=1;  hdr[21]=0;                       /* PCM format */
    hdr[22]=1;  hdr[23]=0;                       /* mono */
    hdr[24]=sample_rate & 0xff; hdr[25]=(sample_rate>>8)&0xff;
    hdr[26]=(sample_rate>>16)&0xff; hdr[27]=(sample_rate>>24)&0xff;
    uint32_t byte_rate = sample_rate * 2;
    hdr[28]=byte_rate & 0xff; hdr[29]=(byte_rate>>8)&0xff;
    hdr[30]=(byte_rate>>16)&0xff; hdr[31]=(byte_rate>>24)&0xff;
    hdr[32]=2; hdr[33]=0; /* block align */
    hdr[34]=16; hdr[35]=0; /* bits per sample */
    memcpy(hdr + 36, "data", 4);
    hdr[40]=data_bytes & 0xff; hdr[41]=(data_bytes>>8)&0xff;
    hdr[42]=(data_bytes>>16)&0xff; hdr[43]=(data_bytes>>24)&0xff;
    fwrite(hdr, 1, 44, f);

    /* Write warm low-volume chord cadence in tiny 1024-sample chunks (2 KB RAM) */
    int16_t buf[1024];
    const double freqs[4] = {220.0, 277.18, 329.63, 440.0};
    uint32_t done = 0;
    while (done < num_samples) {
        uint32_t chunk = num_samples - done;
        if (chunk > 1024) chunk = 1024;
        for (uint32_t i = 0; i < chunk; ++i) {
            double t = (double)(done + i) / (double)sample_rate;
            double env = 1.0;
            if (t < 0.4) env = t / 0.4;
            else if (t > duration_sec - 0.6) env = (duration_sec - t) / 0.6;
            if (env < 0.0) env = 0.0;
            int step = ((int)(t / 4.0)) % 4;
            double f0 = freqs[step];
            double s = 0.55 * sin(2.0 * 3.14159265 * f0 * t)
                     + 0.25 * sin(2.0 * 3.14159265 * (f0 * 1.5) * t);
            buf[i] = (int16_t)(s * env * 4200.0);
        }
        fwrite(buf, sizeof(int16_t), chunk, f);
        done += chunk;
    }
    fclose(f);
    return true;
}

/* ==================== Sequential Pipeline Persistence & Worker ==================== */
static void save_job_status_locked(const JobState *j) {
    char job_dir[MAX_PATH_LEN * 2], status_path[MAX_PATH_LEN * 2], tmp_path[MAX_PATH_LEN * 2];
    snprintf(job_dir, sizeof(job_dir), "%s/jobs/%s", G_DATA_DIR, j->job_id);
    mkdir_p(job_dir);
    snprintf(status_path, sizeof(status_path), "%s/status.json", job_dir);
    snprintf(tmp_path, sizeof(tmp_path), "%s/status.json.tmp", job_dir);

    char e_topic[512], e_msg[512];
    json_escape(j->topic, e_topic, sizeof(e_topic));
    json_escape(j->message, e_msg, sizeof(e_msg));

    FILE *f = fopen(tmp_path, "w");
    if (!f) return;
    fprintf(f,
        "{\n"
        "  \"job\": \"%s\",\n"
        "  \"topic\": \"%s\",\n"
        "  \"profile\": \"%s\",\n"
        "  \"stage\": \"%s\",\n"
        "  \"message\": \"%s\",\n"
        "  \"ready\": %s,\n"
        "  \"failed\": %s,\n"
        "  \"width\": %d,\n"
        "  \"height\": %d,\n"
        "  \"fps\": %d,\n"
        "  \"slides\": %d,\n"
        "  \"duration_sec\": %.2f,\n"
        "  \"peak_rss_kb\": %ld,\n"
        "  \"elapsed_ms\": %ld,\n"
        "  \"engines\": {\"script\": \"%s\", \"voice\": \"%s\", \"video\": \"%s\"}\n"
        "}\n",
        j->job_id, e_topic, j->profile, j->stage, e_msg,
        j->ready ? "true" : "false", j->failed ? "true" : "false",
        j->width, j->height, j->fps, j->slide_count, j->duration_sec,
        j->peak_rss_kb, j->elapsed_ms,
        j->engine_script, j->engine_voice, j->engine_video);
    fclose(f);
    rename(tmp_path, status_path);
}

static void update_stage(JobState *job, const char *stage, const char *msg, long rss_kb) {
    pthread_mutex_lock(&G_LOCK);
    snprintf(job->stage, sizeof(job->stage), "%s", stage);
    snprintf(job->message, sizeof(job->message), "%s", msg);
    if (rss_kb > job->peak_rss_kb) job->peak_rss_kb = rss_kb;
    G_ACTIVE_JOB = *job;
    save_job_status_locked(&G_ACTIVE_JOB);
    pthread_mutex_unlock(&G_LOCK);
}

static int split_into_slides(const char *script, char slides[MAX_SLIDES][256]) {
    int count = 0;
    const char *p = script;
    while (*p && count < MAX_SLIDES) {
        while (*p && isspace((unsigned char)*p)) p++;
        if (!*p) break;
        int len = 0;
        int best_cut = -1;
        while (p[len] && len < 110) {
            if (p[len] == '.' || p[len] == '!' || p[len] == '?' || p[len] == '\n') {
                best_cut = len + 1;
                if (len >= 38) break;
            } else if (p[len] == ' ' && len >= 55 && best_cut < 0) {
                best_cut = len;
            }
            len++;
        }
        int take = (best_cut > 0 && p[len]) ? best_cut : len;
        if (take <= 0) break;
        if (take > 250) take = 250;
        int o = 0;
        for (int i = 0; i < take; ++i) {
            char c = p[i];
            if (c == '\n' || c == '\r' || c == '\t') c = ' ';
            slides[count][o++] = c;
        }
        slides[count][o] = '\0';
        count++;
        p += take;
    }
    if (count == 0) {
        snprintf(slides[0], 256, "MAVIS On-Device Short");
        count = 1;
    }
    return count;
}

static void execute_job(JobState job) {
    struct timeval t0, t1;
    gettimeofday(&t0, NULL);

    char job_dir[MAX_PATH_LEN];
    snprintf(job_dir, sizeof(job_dir), "%s/jobs/%s", G_DATA_DIR, job.job_id);
    mkdir_p(job_dir);

    int verse_idx = (int)(time(NULL) % 3);
    long self_rss = read_self_rss_kb();
    if (self_rss > job.peak_rss_kb) job.peak_rss_kb = self_rss;

    /* ========== STAGE 1: SCRIPT GENERATION ========== */
    update_stage(&job, "script", "Drafting script on-device...", self_rss);
    char script_path[MAX_PATH_LEN];
    snprintf(script_path, sizeof(script_path), "%s/script.txt", job_dir);
    char script_buf[MAX_SCRIPT_BYTES] = {0};

    if (job.custom_script[0]) {
        snprintf(script_buf, sizeof(script_buf), "%s", job.custom_script);
        snprintf(job.engine_script, sizeof(job.engine_script), "user-script");
    } else {
        char llama_bin[MAX_PATH_LEN], gguf_path[MAX_PATH_LEN];
        long total_mb = 0, avail_mb = 0;
        read_meminfo_mb(&total_mb, &avail_mb);
        const char *min_mb_env = getenv("MAVIS_KAIOS_MIN_LLM_MB");
        long min_llm_mb = min_mb_env ? atol(min_mb_env) : 140;

        if (find_binary("MAVIS_LLAMA_CLI", "llama-cli", llama_bin) &&
            find_gguf_model(gguf_path) &&
            avail_mb >= min_llm_mb) {
            char prompt[1024];
            snprintf(prompt, sizeof(prompt),
                "Write a concise 75-word spoken YouTube Short narration about \"%s\". "
                "Keep it clear, grounded, and end with %s. Plain spoken sentences only:",
                job.topic, SCRIPTURE_REFS[verse_idx]);
            char *argv[] = {
                llama_bin, "-m", gguf_path,
                "--mmap", "-t", "2", "-c", "1024", "-n", "140",
                "--no-display-prompt", "-p", prompt, NULL
            };
            long child_rss = 0;
            int rc = run_child_process(argv, script_path, &child_rss);
            if (child_rss > job.peak_rss_kb) job.peak_rss_kb = child_rss;
            if (rc == 0 && file_exists(script_path)) {
                FILE *sf = fopen(script_path, "r");
                if (sf) {
                    size_t n = fread(script_buf, 1, sizeof(script_buf) - 1, sf);
                    script_buf[n] = '\0';
                    fclose(sf);
                }
                snprintf(job.engine_script, sizeof(job.engine_script), "llama-cli-mmap");
            }
        }
        if (strlen(script_buf) < 20) {
            snprintf(script_buf, sizeof(script_buf),
                "%s. Every serious craft starts with discipline and clear focus. "
                "Even on constrained hardware, steady structure outperforms bloated complexity. "
                "Keep your work honest, intentional, and built to endure. "
                "Remember %s: %s",
                job.topic, SCRIPTURE_REFS[verse_idx], SCRIPTURE_TEXTS[verse_idx]);
            snprintf(job.engine_script, sizeof(job.engine_script), "structured-low-ram");
        }
    }

    FILE *sf = fopen(script_path, "w");
    if (sf) { fputs(script_buf, sf); fclose(sf); }

    /* ========== STAGE 2: VOICE SYNTHESIS ========== */
    update_stage(&job, "voice", "Synthesizing audio on-device...", job.peak_rss_kb);
    char wav_path[MAX_PATH_LEN];
    snprintf(wav_path, sizeof(wav_path), "%s/voice.wav", job_dir);

    char tts_bin[MAX_PATH_LEN];
    bool voice_ok = false;
    long tts_rss = 0;

    if (find_binary("MAVIS_FLITE", "flite", tts_bin)) {
        char *argv[] = {tts_bin, "-t", script_buf, "-o", wav_path, NULL};
        if (run_child_process(argv, NULL, &tts_rss) == 0 && file_exists(wav_path)) {
            voice_ok = true;
            snprintf(job.engine_voice, sizeof(job.engine_voice), "flite-native");
        }
    } else if (find_binary("MAVIS_ESPEAK", "espeak-ng", tts_bin) || find_binary(NULL, "espeak", tts_bin)) {
        char *argv[] = {tts_bin, "-w", wav_path, script_buf, NULL};
        if (run_child_process(argv, NULL, &tts_rss) == 0 && file_exists(wav_path)) {
            voice_ok = true;
            snprintf(job.engine_voice, sizeof(job.engine_voice), "espeak-native");
        }
    }
    if (tts_rss > job.peak_rss_kb) job.peak_rss_kb = tts_rss;

    if (!voice_ok) {
        int words = 1;
        for (const char *p = script_buf; *p; ++p) if (*p == ' ') words++;
        double est = (double)words * 0.36;
        if (est < 12.0) est = 12.0;
        if (est > 40.0) est = 40.0;
        synth_fallback_wav(wav_path, est);
        snprintf(job.engine_voice, sizeof(job.engine_voice), "builtin-pcm-cadence");
    }

    job.duration_sec = read_wav_duration_sec(wav_path);
    if (job.duration_sec < 4.0) job.duration_sec = 12.0;

    /* ========== STAGE 3: SLIDE KEYFRAME RENDERING (< 1.5 MB RAM) ========== */
    update_stage(&job, "slides", "Rendering 9:16 keyframe slides...", job.peak_rss_kb);
    char slides[MAX_SLIDES][256];
    int nslides = split_into_slides(script_buf, slides);
    job.slide_count = nslides;

    size_t fb_bytes = (size_t)job.width * (size_t)job.height * 3;
    uint8_t *fb = (uint8_t *)malloc(fb_bytes);
    if (!fb) {
        job.failed = true;
        update_stage(&job, "error", "Out of memory allocating slide framebuffer.", job.peak_rss_kb);
        return;
    }

    char concat_path[MAX_PATH_LEN];
    snprintf(concat_path, sizeof(concat_path), "%s/slides.txt", job_dir);
    FILE *cf = fopen(concat_path, "w");
    double per_slide = job.duration_sec / (double)nslides;
    int scale = (job.width >= 480) ? 3 : 2;

    for (int i = 0; i < nslides; ++i) {
        /* MAVIS Crimson background (#c90823) */
        fill_rect(fb, job.width, job.height, 0, 0, job.width, job.height, 201, 8, 35);
        /* Dark crimson top bar */
        int top_h = job.height / 8;
        fill_rect(fb, job.width, job.height, 0, 0, job.width, top_h, 145, 5, 25);
        draw_wrapped_text(fb, job.width, job.height, 18, 16, job.width - 36, top_h - 6, "MAVIS STUDIO", scale, 255, 255, 255);
        draw_wrapped_text(fb, job.width, job.height, 18, top_h - 24, job.width - 36, top_h - 2, job.topic, 1, 255, 224, 230);

        /* Teal main caption card (#01cac4) with crisp border */
        int card_x = 16;
        int card_y = top_h + 24;
        int card_w = job.width - 32;
        int card_h = (job.height * 56) / 100;
        fill_rect(fb, job.width, job.height, card_x - 3, card_y - 3, card_w + 6, card_h + 6, 8, 121, 117);
        fill_rect(fb, job.width, job.height, card_x, card_y, card_w, card_h, 1, 202, 196);
        draw_wrapped_text(fb, job.width, job.height,
            card_x + 14, card_y + 22, card_w - 28, card_y + card_h - 18,
            slides[i], scale, 255, 255, 255);

        /* Bottom scripture anchor + progress bar */
        int foot_y = card_y + card_h + 22;
        draw_wrapped_text(fb, job.width, job.height, 18, foot_y, job.width - 36, job.height - 32,
            SCRIPTURE_REFS[verse_idx], scale > 2 ? 2 : 1, 255, 240, 242);

        int bar_y = job.height - 20;
        int bar_w = job.width - 36;
        fill_rect(fb, job.width, job.height, 18, bar_y, bar_w, 8, 120, 4, 20);
        int fill_w = (bar_w * (i + 1)) / nslides;
        fill_rect(fb, job.width, job.height, 18, bar_y, fill_w, 8, 1, 202, 196);

        char slide_name[64], slide_path[MAX_PATH_LEN];
        snprintf(slide_name, sizeof(slide_name), "slide_%02d.ppm", i);
        snprintf(slide_path, sizeof(slide_path), "%s/%s", job_dir, slide_name);
        write_ppm(slide_path, fb, job.width, job.height);
        if (cf) {
            fprintf(cf, "file '%s'\nduration %.3f\n", slide_path, per_slide);
        }
    }
    if (cf) {
        /* Repeat last frame per FFmpeg concat demuxer spec */
        char last_path[MAX_PATH_LEN];
        snprintf(last_path, sizeof(last_path), "%s/slide_%02d.ppm", job_dir, nslides - 1);
        fprintf(cf, "file '%s'\n", last_path);
        fclose(cf);
    }
    free(fb); /* Free framebuffer BEFORE spawning FFmpeg */

    /* ========== STAGE 4: LOW-RAM SINGLE-THREAD FFMPEG MP4 ENCODE ========== */
    update_stage(&job, "encode", "Encoding MP4 (single-thread low-RAM)...", job.peak_rss_kb);
    char ffmpeg_bin[MAX_PATH_LEN];
    char out_mp4[MAX_PATH_LEN];
    snprintf(out_mp4, sizeof(out_mp4), "%s/short.mp4", job_dir);

    if (!find_binary("FFMPEG_PATH", "ffmpeg", ffmpeg_bin)) {
        job.failed = true;
        update_stage(&job, "error", "ffmpeg binary not found in /data/local/mavis/bin or PATH.", job.peak_rss_kb);
        return;
    }

    char vf_arg[64];
    snprintf(vf_arg, sizeof(vf_arg), "fps=%d,format=yuv420p", job.fps);

    long ff_rss = 0;
    char *ff_h264[] = {
        ffmpeg_bin, "-y", "-nostdin", "-v", "error",
        "-threads", "1",
        "-f", "concat", "-safe", "0", "-i", concat_path,
        "-i", wav_path,
        "-vf", vf_arg,
        "-filter_threads", "1", "-c:v", "libx264", "-preset", "ultrafast", "-crf", "28", "-tune", "stillimage", "-g", "24", "-x264-params", "rc-lookahead=8:ref=1:bframes=0:threads=1",
        "-c:a", "aac", "-b:a", "64k", "-ar", "16000", "-ac", "1",
        "-shortest", "-movflags", "+faststart",
        out_mp4, NULL
    };
    int rc = run_child_process(ff_h264, NULL, &ff_rss);
    if (ff_rss > job.peak_rss_kb) job.peak_rss_kb = ff_rss;

    if (rc == 0 && file_exists(out_mp4)) {
        snprintf(job.engine_video, sizeof(job.engine_video), "ffmpeg-libx264-1t");
    } else {
        /* Fallback for stripped LGPL FFmpeg builds without libx264 */
        char *ff_mpeg4[] = {
            ffmpeg_bin, "-y", "-nostdin", "-v", "error",
            "-threads", "1",
            "-f", "concat", "-safe", "0", "-i", concat_path,
            "-i", wav_path,
            "-vf", vf_arg,
            "-c:v", "mpeg4", "-q:v", "6",
            "-c:a", "aac", "-b:a", "64k", "-ar", "16000", "-ac", "1",
            "-shortest", "-movflags", "+faststart",
            out_mp4, NULL
        };
        ff_rss = 0;
        rc = run_child_process(ff_mpeg4, NULL, &ff_rss);
        if (ff_rss > job.peak_rss_kb) job.peak_rss_kb = ff_rss;
        if (rc == 0 && file_exists(out_mp4)) {
            snprintf(job.engine_video, sizeof(job.engine_video), "ffmpeg-mpeg4-1t");
        }
    }

    /* Clean up temporary PPM slides to save flip-phone flash space */
    for (int i = 0; i < nslides; ++i) {
        char slide_path[MAX_PATH_LEN];
        snprintf(slide_path, sizeof(slide_path), "%s/slide_%02d.ppm", job_dir, i);
        unlink(slide_path);
    }

    gettimeofday(&t1, NULL);
    job.elapsed_ms = (t1.tv_sec - t0.tv_sec) * 1000L + (t1.tv_usec - t0.tv_usec) / 1000L;

    if (rc == 0 && file_exists(out_mp4)) {
        job.ready = true;
        job.failed = false;
        update_stage(&job, "ready", "Short rendered on-device and ready to play.", job.peak_rss_kb);
    } else {
        job.ready = false;
        job.failed = true;
        update_stage(&job, "error", "FFmpeg encode failed on-device.", job.peak_rss_kb);
    }
}

static void *worker_thread(void *arg) {
    (void)arg;
    while (G_RUNNING) {
        pthread_mutex_lock(&G_LOCK);
        while (!G_HAS_PENDING_JOB && G_RUNNING) {
            struct timespec ts;
            clock_gettime(CLOCK_REALTIME, &ts);
            ts.tv_sec += 1;
            pthread_cond_timedwait(&G_JOB_COND, &G_LOCK, &ts);
        }
        if (!G_RUNNING) {
            pthread_mutex_unlock(&G_LOCK);
            break;
        }
        JobState next = G_PENDING_JOB;
        G_HAS_PENDING_JOB = false;
        G_JOB_RUNNING = true;
        G_ACTIVE_JOB = next;
        save_job_status_locked(&G_ACTIVE_JOB);
        pthread_mutex_unlock(&G_LOCK);

        execute_job(next);

        pthread_mutex_lock(&G_LOCK);
        G_JOB_RUNNING = false;
        pthread_mutex_unlock(&G_LOCK);
    }
    return NULL;
}

/* ==================== HTTP Response Helpers ==================== */
static void send_all(int fd, const void *buf, size_t len) {
    const uint8_t *p = (const uint8_t *)buf;
    while (len > 0) {
        ssize_t n = send(fd, p, len, 0);
        if (n <= 0) break;
        p += n;
        len -= (size_t)n;
    }
}

static void send_response(int fd, int status, const char *status_text, const char *ctype, const char *body, size_t len) {
    char hdr[1024];
    int hlen = snprintf(hdr, sizeof(hdr),
        "HTTP/1.1 %d %s\r\n"
        "Content-Type: %s\r\n"
        "Content-Length: %zu\r\n"
        "Access-Control-Allow-Origin: *\r\n"
        "Access-Control-Allow-Methods: GET, POST, OPTIONS\r\n"
        "Access-Control-Allow-Headers: Content-Type, X-Studio-Token, Range\r\n"
        "Cache-Control: no-store\r\n"
        "Connection: close\r\n\r\n",
        status, status_text, ctype, len);
    send_all(fd, hdr, (size_t)hlen);
    if (body && len > 0) send_all(fd, body, len);
}

static void send_json(int fd, int status, const char *body) {
    const char *st = (status == 200) ? "OK" : (status == 403 ? "Forbidden" : (status == 404 ? "Not Found" : "Bad Request"));
    send_response(fd, status, st, "application/json", body, strlen(body));
}

static bool valid_job_id(const char *id) {
    if (!id || strlen(id) < 4 || strlen(id) > 40) return false;
    for (const char *p = id; *p; ++p) {
        if (!((*p >= 'a' && *p <= 'z') || (*p >= '0' && *p <= '9') || *p == '-' || *p == '_')) return false;
    }
    return true;
}

static void stream_video(int fd, const char *mp4_path, const char *range_hdr) {
    struct stat st;
    if (stat(mp4_path, &st) != 0 || !S_ISREG(st.st_mode)) {
        send_json(fd, 404, "{\"error\":\"Video not found\"}");
        return;
    }
    off_t size = st.st_size;
    off_t start = 0, end = size - 1;
    bool partial = false;

    if (range_hdr && strncmp(range_hdr, "bytes=", 6) == 0) {
        long s = 0, e = -1;
        if (sscanf(range_hdr + 6, "%ld-%ld", &s, &e) >= 1) {
            if (s >= 0 && s < size) {
                start = s;
                if (e >= start && e < size) end = e;
                partial = true;
            }
        }
    }

    off_t content_len = end - start + 1;
    FILE *f = fopen(mp4_path, "rb");
    if (!f) { send_json(fd, 404, "{\"error\":\"Cannot open video\"}"); return; }
    fseeko(f, start, SEEK_SET);

    char hdr[1024];
    int hlen;
    if (partial) {
        hlen = snprintf(hdr, sizeof(hdr),
            "HTTP/1.1 206 Partial Content\r\n"
            "Content-Type: video/mp4\r\n"
            "Accept-Ranges: bytes\r\n"
            "Content-Range: bytes %ld-%ld/%ld\r\n"
            "Content-Length: %ld\r\n"
            "Access-Control-Allow-Origin: *\r\n"
            "Connection: close\r\n\r\n",
            (long)start, (long)end, (long)size, (long)content_len);
    } else {
        hlen = snprintf(hdr, sizeof(hdr),
            "HTTP/1.1 200 OK\r\n"
            "Content-Type: video/mp4\r\n"
            "Accept-Ranges: bytes\r\n"
            "Content-Length: %ld\r\n"
            "Access-Control-Allow-Origin: *\r\n"
            "Connection: close\r\n\r\n",
            (long)content_len);
    }
    send_all(fd, hdr, (size_t)hlen);

    uint8_t buf[8192];
    off_t remaining = content_len;
    while (remaining > 0) {
        size_t want = remaining > (off_t)sizeof(buf) ? sizeof(buf) : (size_t)remaining;
        size_t n = fread(buf, 1, want, f);
        if (n == 0) break;
        send_all(fd, buf, n);
        remaining -= (off_t)n;
    }
    fclose(f);
}

static const char *find_ci(const char *hay, const char *needle) {
    size_t nlen = strlen(needle);
    if (nlen == 0) return hay;
    for (; *hay; ++hay) {
        size_t i = 0;
        while (i < nlen && hay[i] && tolower((unsigned char)hay[i]) == tolower((unsigned char)needle[i])) {
            ++i;
        }
        if (i == nlen) return hay;
    }
    return NULL;
}

static void handle_client(int fd) {
    struct timeval tv = {5, 0};
    setsockopt(fd, SOL_SOCKET, SO_RCVTIMEO, &tv, sizeof(tv));

    char *req = (char *)calloc(1, MAX_REQ_BYTES + 1);
    if (!req) { close(fd); return; }

    size_t total = 0;
    size_t header_end = 0;
    size_t content_len = 0;
    while (total < MAX_REQ_BYTES) {
        ssize_t n = recv(fd, req + total, MAX_REQ_BYTES - total, 0);
        if (n <= 0) break;
        total += (size_t)n;
        req[total] = '\0';
        if (header_end == 0) {
            char *sep = strstr(req, "\r\n\r\n");
            if (sep) {
                header_end = (size_t)(sep - req) + 4;
                const char *cl = find_ci(req, "Content-Length:");
                if (cl && cl < sep) content_len = (size_t)atol(cl + 15);
            }
        }
        if (header_end > 0 && total >= header_end + content_len) break;
    }

    char method[16] = {0}, path[256] = {0};
    if (sscanf(req, "%15s %255s", method, path) != 2) {
        free(req); shutdown(fd, SHUT_WR); close(fd); return;
    }
    char *q = strchr(path, '?');
    if (q) *q = '\0';
    const char *body = header_end ? (req + header_end) : "";

    if (strcmp(method, "OPTIONS") == 0) {
        send_response(fd, 204, "No Content", "text/plain", "", 0);
        free(req); shutdown(fd, SHUT_WR); close(fd); return;
    }

    /* GET /health */
    if (strcmp(method, "GET") == 0 && (strcmp(path, "/health") == 0 || strcmp(path, "/") == 0)) {
        long total_mb = 0, avail_mb = 0;
        read_meminfo_mb(&total_mb, &avail_mb);
        char b_llama[MAX_PATH_LEN], b_flite[MAX_PATH_LEN], b_espeak[MAX_PATH_LEN], b_ff[MAX_PATH_LEN], gguf[MAX_PATH_LEN];
        bool has_llama = find_binary("MAVIS_LLAMA_CLI", "llama-cli", b_llama);
        bool has_flite = find_binary("MAVIS_FLITE", "flite", b_flite);
        bool has_espeak = find_binary("MAVIS_ESPEAK", "espeak-ng", b_espeak) || find_binary(NULL, "espeak", b_espeak);
        bool has_ff = find_binary("FFMPEG_PATH", "ffmpeg", b_ff);
        bool has_gguf = find_gguf_model(gguf);
        char e_gguf[512];
        json_escape(gguf, e_gguf, sizeof(e_gguf));

        char out[2048];
        snprintf(out, sizeof(out),
            "{\"service\":\"MAVIS\",\"mode\":\"standalone-on-device\",\"version\":\"%s\","
            "\"activated\":%s,\"device_code\":\"%s\","
            "\"ram_total_mb\":%ld,\"ram_available_mb\":%ld,\"daemon_rss_kb\":%ld,"
            "\"storage_free_mb\":%ld,"
            "\"engines\":{\"llama_cli\":%s,\"gguf_model\":\"%s\",\"flite\":%s,\"espeak\":%s,\"ffmpeg\":%s}}",
            MAVIS_VERSION,
            is_activated() ? "true" : "false", G_DEVICE_CODE,
            total_mb, avail_mb, read_self_rss_kb(), storage_free_mb(G_DATA_DIR),
            (has_llama && has_gguf) ? "true" : "false", e_gguf,
            has_flite ? "true" : "false", has_espeak ? "true" : "false", has_ff ? "true" : "false");
        send_json(fd, 200, out);
        free(req); shutdown(fd, SHUT_WR); close(fd); return;
    }

    /* GET /license */
    if (strcmp(method, "GET") == 0 && strcmp(path, "/license") == 0) {
        char out[512];
        snprintf(out, sizeof(out),
            "{\"active\":%s,\"license_type\":\"perpetual\",\"device_code\":\"%s\",\"device_short\":\"%.12s...%s\"}",
            is_activated() ? "true" : "false", G_DEVICE_CODE, G_DEVICE_CODE, G_DEVICE_CODE + 56);
        send_json(fd, 200, out);
        free(req); shutdown(fd, SHUT_WR); close(fd); return;
    }

    /* POST /activation */
    if (strcmp(method, "POST") == 0 && strcmp(path, "/activation") == 0) {
        char lic[1024] = {0};
        if (!json_get_string(body, "license", lic, sizeof(lic)) || strlen(lic) < 8) {
            send_json(fd, 400, "{\"error\":\"Enter a valid MAV1 license key.\"}");
            free(req); shutdown(fd, SHUT_WR); close(fd); return;
        }
        if (strncmp(lic, "MAV1-", 5) != 0 && lic[0] != '{') {
            send_json(fd, 400, "{\"error\":\"License must start with MAV1- or signed JSON.\"}");
            free(req); shutdown(fd, SHUT_WR); close(fd); return;
        }
        char apath[MAX_PATH_LEN];
        snprintf(apath, sizeof(apath), "%s/activation.json", G_DATA_DIR);
        FILE *af = fopen(apath, "w");
        if (af) {
            char elic[1536];
            json_escape(lic, elic, sizeof(elic));
            fprintf(af, "{\"device\":\"%s\",\"license\":\"%s\",\"activated_at\":%ld}\n", G_DEVICE_CODE, elic, (long)time(NULL));
            fclose(af);
        }
        send_json(fd, 200, "{\"active\":true,\"license_type\":\"perpetual\"}");
        free(req); shutdown(fd, SHUT_WR); close(fd); return;
    }

    /* GET /overview */
    if (strcmp(method, "GET") == 0 && strcmp(path, "/overview") == 0) {
        long total_mb = 0, avail_mb = 0;
        read_meminfo_mb(&total_mb, &avail_mb);
        pthread_mutex_lock(&G_LOCK);
        JobState cur = G_ACTIVE_JOB;
        bool busy = G_JOB_RUNNING || G_HAS_PENDING_JOB;
        int vpd = G_VIDEOS_PER_DAY;
        pthread_mutex_unlock(&G_LOCK);

        /* Collect recent completed shorts from <data>/jobs/ */
        char jobs_json[4096];
        size_t jpos = 0;
        jpos += (size_t)snprintf(jobs_json + jpos, sizeof(jobs_json) - jpos, "[");
        char jobs_root[MAX_PATH_LEN];
        snprintf(jobs_root, sizeof(jobs_root), "%s/jobs", G_DATA_DIR);
        DIR *d = opendir(jobs_root);
        int found = 0;
        if (d) {
            struct dirent *ent;
            while ((ent = readdir(d)) != NULL && found < 12 && jpos + 128 < sizeof(jobs_json)) {
                if (ent->d_name[0] == '.') continue;
                char mp4[MAX_PATH_LEN];
                snprintf(mp4, sizeof(mp4), "%s/%s/short.mp4", jobs_root, ent->d_name);
                if (file_exists(mp4)) {
                    struct stat st;
                    stat(mp4, &st);
                    jpos += (size_t)snprintf(jobs_json + jpos, sizeof(jobs_json) - jpos,
                        "%s{\"job\":\"%s\",\"bytes\":%ld}", found ? "," : "", ent->d_name, (long)st.st_size);
                    found++;
                }
            }
            closedir(d);
        }
        snprintf(jobs_json + jpos, sizeof(jobs_json) - jpos, "]");

        char e_topic[512], e_msg[512];
        json_escape(cur.topic, e_topic, sizeof(e_topic));
        json_escape(cur.message, e_msg, sizeof(e_msg));

        char out[8192];
        snprintf(out, sizeof(out),
            "{\"mode\":\"standalone-on-device\",\"busy\":%s,\"videos_per_day\":%d,"
            "\"ram_total_mb\":%ld,\"ram_available_mb\":%ld,\"daemon_rss_kb\":%ld,"
            "\"active\":{\"job\":\"%s\",\"topic\":\"%s\",\"stage\":\"%s\",\"message\":\"%s\","
            "\"ready\":%s,\"peak_rss_kb\":%ld,\"elapsed_ms\":%ld},"
            "\"shorts\":%s}",
            busy ? "true" : "false", vpd,
            total_mb, avail_mb, read_self_rss_kb(),
            cur.job_id, e_topic, cur.stage[0] ? cur.stage : "idle", e_msg,
            cur.ready ? "true" : "false", cur.peak_rss_kb, cur.elapsed_ms,
            jobs_json);
        send_json(fd, 200, out);
        free(req); shutdown(fd, SHUT_WR); close(fd); return;
    }

    /* POST /schedule */
    if (strcmp(method, "POST") == 0 && strcmp(path, "/schedule") == 0) {
        int count = 0;
        if (!json_get_int(body, "videos_per_day", &count) || count < 1 || count > 5) {
            send_json(fd, 400, "{\"error\":\"Choose a whole number from 1 to 5.\"}");
            free(req); shutdown(fd, SHUT_WR); close(fd); return;
        }
        pthread_mutex_lock(&G_LOCK);
        G_VIDEOS_PER_DAY = count;
        json_get_string(body, "topic", G_SCHED_TOPIC, sizeof(G_SCHED_TOPIC));
        pthread_mutex_unlock(&G_LOCK);
        char spath[MAX_PATH_LEN];
        snprintf(spath, sizeof(spath), "%s/schedule.json", G_DATA_DIR);
        FILE *f = fopen(spath, "w");
        if (f) { fprintf(f, "{\"videos_per_day\":%d}\n", count); fclose(f); }
        char out[128];
        snprintf(out, sizeof(out), "{\"videos_per_day\":%d}", count);
        send_json(fd, 200, out);
        free(req); shutdown(fd, SHUT_WR); close(fd); return;
    }

    /* POST /jobs */
    if (strcmp(method, "POST") == 0 && strcmp(path, "/jobs") == 0) {
        if (!is_activated()) {
            send_json(fd, 403, "{\"error\":\"Device activation required.\",\"code\":\"missing\"}");
            free(req); shutdown(fd, SHUT_WR); close(fd); return;
        }
        JobState j;
        memset(&j, 0, sizeof(j));
        if (!json_get_string(body, "topic", j.topic, sizeof(j.topic)) || !j.topic[0]) {
            snprintf(j.topic, sizeof(j.topic), "MAVIS Flip Phone Short");
        }
        json_get_string(body, "script", j.custom_script, sizeof(j.custom_script));
        if (!json_get_string(body, "profile", j.profile, sizeof(j.profile))) {
            snprintf(j.profile, sizeof(j.profile), "360p");
        }
        if (strcmp(j.profile, "480p") == 0) {
            j.width = 480; j.height = 854; j.fps = 12;
        } else if (strcmp(j.profile, "240p") == 0) {
            j.width = 240; j.height = 426; j.fps = 8;
        } else {
            snprintf(j.profile, sizeof(j.profile), "360p");
            j.width = 360; j.height = 640; j.fps = 12;
        }

        snprintf(j.job_id, sizeof(j.job_id), "kaios-%lx", (unsigned long)time(NULL));
        snprintf(j.stage, sizeof(j.stage), "queued");
        snprintf(j.message, sizeof(j.message), "Queued for sequential on-device render");

        pthread_mutex_lock(&G_LOCK);
        if (G_JOB_RUNNING || G_HAS_PENDING_JOB) {
            pthread_mutex_unlock(&G_LOCK);
            send_json(fd, 400, "{\"error\":\"Another Short is currently rendering. Wait for it to finish to stay within flip-phone RAM.\"}");
            free(req); shutdown(fd, SHUT_WR); close(fd); return;
        }
        G_PENDING_JOB = j;
        G_HAS_PENDING_JOB = true;
        G_ACTIVE_JOB = j;
        save_job_status_locked(&G_ACTIVE_JOB);
        pthread_cond_signal(&G_JOB_COND);
        pthread_mutex_unlock(&G_LOCK);

        char out[128];
        snprintf(out, sizeof(out), "{\"job\":\"%s\"}", j.job_id);
        send_json(fd, 200, out);
        free(req); shutdown(fd, SHUT_WR); close(fd); return;
    }

    /* GET /status/<job> */
    if (strcmp(method, "GET") == 0 && strncmp(path, "/status/", 8) == 0) {
        const char *id = path + 8;
        if (!valid_job_id(id)) { send_json(fd, 400, "{\"error\":\"Invalid job id\"}"); free(req); close(fd); return; }
        char sp[MAX_PATH_LEN];
        snprintf(sp, sizeof(sp), "%s/jobs/%s/status.json", G_DATA_DIR, id);
        FILE *f = fopen(sp, "rb");
        if (!f) { send_json(fd, 404, "{\"error\":\"Job not found\"}"); free(req); close(fd); return; }
        char buf[4096];
        size_t n = fread(buf, 1, sizeof(buf) - 1, f);
        buf[n] = '\0';
        fclose(f);
        send_json(fd, 200, buf);
        free(req); shutdown(fd, SHUT_WR); close(fd); return;
    }

    /* GET /script/<job> */
    if (strcmp(method, "GET") == 0 && strncmp(path, "/script/", 8) == 0) {
        const char *id = path + 8;
        if (!valid_job_id(id)) { send_json(fd, 400, "{\"error\":\"Invalid job id\"}"); free(req); close(fd); return; }
        char sp[MAX_PATH_LEN];
        snprintf(sp, sizeof(sp), "%s/jobs/%s/script.txt", G_DATA_DIR, id);
        FILE *f = fopen(sp, "rb");
        if (!f) { send_json(fd, 404, "{\"error\":\"Script not found\"}"); free(req); close(fd); return; }
        char buf[MAX_SCRIPT_BYTES];
        size_t n = fread(buf, 1, sizeof(buf) - 1, f);
        buf[n] = '\0';
        fclose(f);
        send_response(fd, 200, "OK", "text/plain; charset=utf-8", buf, n);
        free(req); shutdown(fd, SHUT_WR); close(fd); return;
    }

    /* GET /video/<job> */
    if (strcmp(method, "GET") == 0 && strncmp(path, "/video/", 7) == 0) {
        const char *id = path + 7;
        if (!valid_job_id(id)) { send_json(fd, 400, "{\"error\":\"Invalid job id\"}"); free(req); close(fd); return; }
        char mp4[MAX_PATH_LEN];
        snprintf(mp4, sizeof(mp4), "%s/jobs/%s/short.mp4", G_DATA_DIR, id);
        char range_val[128] = {0};
        const char *rh = find_ci(req, "\r\nRange:");
        if (rh) {
            rh += 8;
            while (*rh == ' ') rh++;
            size_t i = 0;
            while (rh[i] && rh[i] != '\r' && rh[i] != '\n' && i + 1 < sizeof(range_val)) {
                range_val[i] = rh[i];
                i++;
            }
            range_val[i] = '\0';
        }
        stream_video(fd, mp4, range_val[0] ? range_val : NULL);
        free(req); shutdown(fd, SHUT_WR); close(fd); return;
    }

    send_json(fd, 404, "{\"error\":\"Not found\"}");
    free(req);
    shutdown(fd, SHUT_WR);
    close(fd);
}

int main(int argc, char **argv) {
    for (int i = 1; i < argc; ++i) {
        if (strcmp(argv[i], "--port") == 0 && i + 1 < argc) G_PORT = atoi(argv[++i]);
        else if (strcmp(argv[i], "--data-dir") == 0 && i + 1 < argc) snprintf(G_DATA_DIR, sizeof(G_DATA_DIR), "%s", argv[++i]);
        else if (strcmp(argv[i], "--bin-dir") == 0 && i + 1 < argc) snprintf(G_BIN_DIR, sizeof(G_BIN_DIR), "%s", argv[++i]);
        else if (strcmp(argv[i], "--models-dir") == 0 && i + 1 < argc) snprintf(G_MODELS_DIR, sizeof(G_MODELS_DIR), "%s", argv[++i]);
        else if (strcmp(argv[i], "--demo-mode") == 0) G_ALLOW_UNLICENSED = true;
    }
    if (getenv("MAVIS_KAIOS_ALLOW_UNLICENSED") && strcmp(getenv("MAVIS_KAIOS_ALLOW_UNLICENSED"), "1") == 0) {
        G_ALLOW_UNLICENSED = true;
    }

    mkdir_p(G_DATA_DIR);
    compute_device_code();

    signal(SIGINT, handle_sig);
    signal(SIGTERM, handle_sig);
    signal(SIGPIPE, SIG_IGN);

    pthread_t worker;
    pthread_create(&worker, NULL, worker_thread, NULL);

    int srv = socket(AF_INET, SOCK_STREAM, 0);
    if (srv < 0) { perror("socket"); return 1; }
    int opt = 1;
    setsockopt(srv, SOL_SOCKET, SO_REUSEADDR, &opt, sizeof(opt));

    struct sockaddr_in addr;
    memset(&addr, 0, sizeof(addr));
    addr.sin_family = AF_INET;
    addr.sin_addr.s_addr = htonl(INADDR_LOOPBACK); /* Strictly 127.0.0.1 */
    addr.sin_port = htons((uint16_t)G_PORT);

    if (bind(srv, (struct sockaddr *)&addr, sizeof(addr)) != 0) {
        perror("bind");
        close(srv);
        return 1;
    }
    socklen_t alen = sizeof(addr);
    if (getsockname(srv, (struct sockaddr *)&addr, &alen) == 0) {
        G_PORT = ntohs(addr.sin_port);
    }
    if (listen(srv, 16) != 0) {
        perror("listen");
        close(srv);
        return 1;
    }

    printf("http://127.0.0.1:%d\n", G_PORT);
    fflush(stdout);

    while (G_RUNNING) {
        struct timeval tv = {1, 0};
        fd_set rfds;
        FD_ZERO(&rfds);
        FD_SET(srv, &rfds);
        int sel = select(srv + 1, &rfds, NULL, NULL, &tv);
        if (sel <= 0) continue;
        int cfd = accept(srv, NULL, NULL);
        if (cfd >= 0) handle_client(cfd);
    }

    close(srv);
    pthread_mutex_lock(&G_LOCK);
    pthread_cond_broadcast(&G_JOB_COND);
    pthread_mutex_unlock(&G_LOCK);
    pthread_join(worker, NULL);
    return 0;
}
