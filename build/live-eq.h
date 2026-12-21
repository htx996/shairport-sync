// Seven stereo peaking filters. Only the control thread touches the shared volume.
#ifndef SPS_LIVE_EQ_H
#define SPS_LIVE_EQ_H
#include <fcntl.h>
#include <math.h>
#include <sys/stat.h>
#include <pthread.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <unistd.h>

#define EQ_COUNT 7
static const double eq_hz[EQ_COUNT] = {60, 150, 400, 1000, 2400, 6000, 12000};

// EQ1, on/off, then seven signed half-dB steps. One atomic snapshot per block.
// Encode zero as bypass. Byte values 1..49 represent -12..+12 dB.
static uint64_t eq_read(const char *path) {
  int fd = open(path, O_RDONLY | O_NONBLOCK | O_NOFOLLOW | O_CLOEXEC);
  if (fd < 0)
    return 0;
  struct stat info;
  char line[80] = {0}, extra;
  int v[EQ_COUNT], enabled;
  int valid = !fstat(fd, &info) && S_ISREG(info.st_mode) &&
              info.st_size > 0 && info.st_size < (off_t)sizeof line &&
              read(fd, line, sizeof line - 1) == info.st_size &&
              line[info.st_size - 1] == '\n' &&
              sscanf(line, "EQ1 %1d %3d %3d %3d %3d %3d %3d %3d %c", &enabled,
                     v, v+1, v+2, v+3, v+4, v+5, v+6, &extra) == EQ_COUNT + 1 && enabled == 1;
  close(fd);
  if (!valid)
    return 0;
  uint64_t snapshot = 0;
  for (int i = 0; i < EQ_COUNT; i++) {
    if (v[i] < -24 || v[i] > 24)
      return 0;
    if (v[i])
      snapshot |= (uint64_t)(v[i] + 25) << (8*i);
  }
  return snapshot;
}

typedef struct {
  double b0, b1, b2, a1, a2, z1[2], z2[2];
} eq_peak;

typedef struct {
  uint64_t snapshot;
  int count;
  double scale;
  eq_peak peaks[EQ_COUNT];
} eq_bank;

typedef struct {
  eq_bank current, next;
  unsigned rate, fade;
} eq_stream;

static void eq_design(eq_bank *bank, uint64_t snapshot, unsigned rate) {
  *bank = (eq_bank){.snapshot = snapshot, .scale = 1};
  double boost = 0;
  for (int i = 0; i < EQ_COUNT; i++) {
    int step = (snapshot >> (8*i)) & 255;
    if (!step || eq_hz[i] >= rate * 0.5)
      continue;
    double db = (step - 25) * 0.5;
    if (db > boost)
      boost = db;
    // RBJ peaking EQ, Q = 1.4. Transposed direct form II, independent L/R state.
    double a = pow(10, db / 40), w = 6.283185307179586 * eq_hz[i] / rate;
    double alpha = sin(w) / (2 * 1.4), norm = 1 / (1 + alpha/a);
    eq_peak *p = &bank->peaks[bank->count++];
    p->b0 = (1 + alpha*a) * norm;
    p->b1 = p->a1 = -2 * cos(w) * norm;
    p->b2 = (1 - alpha*a) * norm;
    p->a2 = (1 - alpha/a) * norm;
  }
  // Allow for the overlap of neighbouring bands. Saturate transients at output.
  bank->scale = pow(10, -1.3 * boost / 20);
}

static inline double eq_sample(eq_bank *bank, int ch, double x) {
  for (int i = 0; i < bank->count; i++) {
    eq_peak *p = &bank->peaks[i];
    double y = p->b0*x + p->z1[ch];
    p->z1[ch] = p->b1*x - p->a1*y + p->z2[ch];
    p->z2[ch] = p->b2*x - p->a2*y;
    if (fabs(p->z1[ch]) < 1e-20) p->z1[ch] = 0;
    if (fabs(p->z2[ch]) < 1e-20) p->z2[ch] = 0;
    x = y;
  }
  return x * bank->scale;
}

static void eq_process(eq_stream *s, uint64_t target, int32_t *pcm, int frames, unsigned rate) {
  if (rate < 8000 || rate > 384000)
    return;
  if (rate != s->rate) {
    s->rate = rate;
    s->fade = 0;
    eq_design(&s->current, target, rate);
  }
  unsigned duration = rate / 40; // Crossfade over 25 ms, including bypass changes.
  if (!s->fade && target != s->current.snapshot) {
    eq_design(&s->next, target, rate);
    s->fade = duration;
  }
  if (!s->fade && !s->current.count)
    return;
  for (int i = 0; i < frames; i++) {
    double mix = s->fade ? (duration - s->fade + 1) / (double)duration : 0;
    for (int ch = 0; ch < 2; ch++, pcm++) {
      double out = eq_sample(&s->current, ch, *pcm);
      if (s->fade)
        out += mix * (eq_sample(&s->next, ch, *pcm) - out);
      *pcm = out > INT32_MAX ? INT32_MAX : out < INT32_MIN ? INT32_MIN : (int32_t)out;
    }
    if (s->fade && --s->fade == 0)
      s->current = s->next;
  }
}

typedef struct {
  pthread_t thread;
  uint64_t snapshot;
  int running;
} eq_reader;

static void *eq_watch(void *arg) {
  eq_reader *reader = arg;
  const char *path = getenv("SPS_EQ_PATH");
  if (!path || !*path)
    path = "/config/live-eq.v1";
  while (__atomic_load_n(&reader->running, __ATOMIC_RELAXED)) {
    __atomic_store_n(&reader->snapshot, eq_read(path), __ATOMIC_RELAXED);
    usleep(50000);
  }
  return NULL;
}

static int eq_start(eq_reader *reader) {
  pthread_attr_t attr;
  if (pthread_attr_init(&attr))
    return -1;
  // Do not inherit a real-time playback scheduling policy for file I/O.
  int err = pthread_attr_setinheritsched(&attr, PTHREAD_EXPLICIT_SCHED);
  reader->running = 1;
  if (!err)
    err = pthread_create(&reader->thread, &attr, eq_watch, reader);
  pthread_attr_destroy(&attr);
  if (err)
    reader->running = 0;
  return err;
}

static void eq_stop(void *arg) {
  eq_reader *reader = arg;
  if (__atomic_exchange_n(&reader->running, 0, __ATOMIC_RELAXED))
    pthread_join(reader->thread, NULL);
}
#endif
