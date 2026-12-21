#include "live-eq.h"
#include <assert.h>

static void write_line(const char *path, const char *text) {
  FILE *f = fopen(path, "w");
  assert(f && fputs(text, f) >= 0 && fclose(f) == 0);
}

static void wait_for_eq(eq_reader *r, uint64_t expected) {
  for (int i = 0; i < 100; i++) {
    if (__atomic_load_n(&r->snapshot, __ATOMIC_RELAXED) == expected)
      return;
    usleep(10000);
  }
  assert(0 && "EQ reader did not pick up live change");
}

static void check_tone(int rate, int band, int db) {
  eq_stream s = {0};
  uint64_t target = (uint64_t)(25 + db*2) << (8*band);
  double in = 0, out = 0;
  for (int i = 0; i < rate; i++) {
    int32_t frame[] = {(int32_t)(10000000 * sin(6.283185307179586*eq_hz[band]*i/rate)), 0};
    double x = frame[0];
    eq_process(&s, target, frame, 1, rate);
    assert(frame[1] == 0);
    if (i >= rate/2) {
      in += x*x;
      out += (double)frame[0]*frame[0];
    }
  }
  assert(fabs(10*log10(out/in) - (db > 0 ? -0.3*db : db)) < 0.02);
}

int main(void) {
  char path[] = "/tmp/eq-XXXXXX";
  int fd = mkstemp(path);
  assert(fd >= 0);
  close(fd);
  assert(setenv("SPS_EQ_PATH", path, 1) == 0);
  eq_reader r = {0};
  assert(eq_start(&r) == 0);
  write_line(path, "EQ1 1 0 0 0 -12 0 0 0\n");
  uint64_t target = (uint64_t)13 << 24;
  wait_for_eq(&r, target);
  write_line(path, "EQ1 0 0 0 0 -12 0 0 0\n");
  wait_for_eq(&r, 0);
  eq_stop(&r);
  write_line(path, "EQ1 1 0 0 0 0 0 0 0\n");
  assert(!eq_read(path));
  write_line(path, "EQ1 1 25 0 0 0 0 0 0\n");
  assert(!eq_read(path));
  write_line(path, "EQ1 1 2 3 4\n");
  assert(!eq_read(path));
  unlink(path);
  assert(!eq_read(path));
  for (int b = 0; b < EQ_COUNT; b++) {
    check_tone(44100, b, -6);
    check_tone(48000, b, 6);
  }
  eq_stream s = {0};
  int32_t pcm[] = {INT32_MIN, INT32_MAX, -1, 1};
  int32_t original[4];
  memcpy(original, pcm, sizeof pcm);
  eq_process(&s, 0, pcm, 2, 48000);
  assert(memcmp(pcm, original, sizeof pcm) == 0);
  eq_process(&s, target, pcm, 2, 48000);
  assert(s.fade == 1198 && pcm[0] < -2140000000 && pcm[1] > 2140000000);
  int32_t silence[2400] = {0};
  eq_process(&s, target, silence, 1200, 48000);
  assert(!s.fade && s.current.snapshot == target);
  eq_process(&s, 0, silence, 1200, 48000);
  assert(!s.fade && !s.current.count);
  eq_process(&s, 0, original, 2, 48000);
  assert(original[0] == INT32_MIN && original[1] == INT32_MAX);
  eq_process(&s, target, original, 2, 44100);
  assert(!s.fade && s.current.snapshot == target);
  puts("Live EQ: control reader, bypass, 7 bands, L/R isolation, fades and rate change passed");
}
