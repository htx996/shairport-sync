"""Compile Shairport Sync's actual write function with a simulated PCM device."""

from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory


stubs = r"""
#include <assert.h>
#include <errno.h>
#include <pthread.h>
#include <stdbool.h>
#include <stdio.h>
#include <string.h>
#include <unistd.h>

#ifndef ESTRPIPE
#define ESTRPIPE 86
#endif

typedef enum { SND_PCM_STATE_PREPARED, SND_PCM_STATE_RUNNING, SND_PCM_STATE_XRUN } snd_pcm_state_t;
typedef long snd_pcm_sframes_t;
static void *alsa_handle;
static snd_pcm_state_t device_state;
static int recovery_result, write_error, delay_error, recoveries, writes, fatal_error;
static int frames_sent_for_playing, stall_monitor_new_frame_count;
static bool frames_sent_break_occurred;

#define debug(level, ...) ((void)0)

static int delay_and_status(snd_pcm_state_t *state, snd_pcm_sframes_t *delay, void *unused) {
  (void)unused;
  *state = device_state;
  *delay = 0;
  return delay_error;
}

static int snd_pcm_recover(void *handle, int status, int silent) {
  (void)handle;
  (void)silent;
  if (status != -EPIPE)
    return status;
  recoveries++;
  if (recovery_result == 0)
    device_state = SND_PCM_STATE_PREPARED;
  return recovery_result;
}

static int alsa_pcm_write(void *handle, void *buffer, int samples) {
  (void)handle;
  (void)buffer;
  writes++;
  if (device_state == SND_PCM_STATE_XRUN)
    return -EPIPE;
  return write_error ? write_error : samples;
}

static int snd_pcm_resume(void *handle) { (void)handle; return -ENOSYS; }
static int snd_pcm_prepare(void *handle) { (void)handle; return 0; }
static void handle_unfixable_error(int status) { fatal_error = status; }

static void reset(snd_pcm_state_t state) {
  device_state = state;
  delay_error = recovery_result = write_error = recoveries = writes = fatal_error = 0;
  frames_sent_for_playing = stall_monitor_new_frame_count = 0;
  frames_sent_break_occurred = false;
}
"""

checks = r"""
int main(void) {
  char buffer[4] = {0};

  reset(SND_PCM_STATE_XRUN);
  assert(do_play(buffer, 1) == 1);
  assert(recoveries == 1 && writes == 1 && frames_sent_for_playing == 1);
  assert(stall_monitor_new_frame_count == 1 && frames_sent_break_occurred);

  reset(SND_PCM_STATE_XRUN);
  recovery_result = -ENODEV;
  assert(do_play(buffer, 1) == -ENODEV);
  assert(recoveries == 1 && writes == 0 && fatal_error == ENODEV);
  assert(frames_sent_for_playing == 0 && frames_sent_break_occurred);

  reset(SND_PCM_STATE_RUNNING);
  assert(do_play(buffer, 1) == 1);
  assert(recoveries == 0 && writes == 1 && !frames_sent_break_occurred);

  reset(SND_PCM_STATE_RUNNING);
  write_error = -EPIPE;
  assert(do_play(buffer, 1) == 0);
  assert(recoveries == 1 && writes == 1 && frames_sent_break_occurred);

  reset(SND_PCM_STATE_RUNNING);
  delay_error = -EIO;
  assert(do_play(buffer, 1) == -EIO);
  assert(recoveries == 0 && writes == 0);
  puts("ALSA XRUN recovery tests passed");
}
"""


def main():
    source = Path(sys.argv[1]).read_text()
    start = source.index("static int do_play(void *buf, int samples) {")
    end = source.index("\nstatic int do_open()", start)
    with TemporaryDirectory() as directory:
        test = Path(directory) / "test.c"
        executable = Path(directory) / "test"
        test.write_text(stubs + source[start:end] + checks)
        subprocess.run(["cc", "-pthread", str(test), "-o", str(executable)], check=True)
        subprocess.run([str(executable)], check=True)


if __name__ == "__main__":
    main()
