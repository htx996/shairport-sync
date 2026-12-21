"""Replay pause/flush/resume orderings in the pinned buffered-audio C loop."""
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory

# Stub the transport, clock, decoder and output. Compile the actual transition,
# flush and stale-timestamp decisions, including upstream's 23-bit arithmetic.
harness = r"""
#include <assert.h>
#include <stdint.h>
#include <stddef.h>
#include <stdio.h>
#include "utilities/mod23.h"
#define MAX_DEFERRED_FLUSH_REQUESTS 1
#define CONFIG_METADATA 1
#define CONFIG_CONVOLUTION 1
#define debug(...) ((void)0)
#define debug_conn(...) ((void)0)
#define SSRC_NONE 0
#define get_ssrc_block_length(ssrc) 1024
#define ssrc_is_aac(ssrc) 0
#define reset_input_bitrate(c) ((void)0)
#define convolver_clear_state() ((void)0)
static int locked, resets;
#define pthread_mutex_lock(m) do { assert(!locked); locked = 1; } while (0)
#define pthread_mutex_unlock(m) do { assert(locked); locked = 0; } while (0)
#define pthread_mutex_lock_and_cleanup_push(m) { pthread_mutex_lock(m)
#define pthread_cleanup_pop(x) pthread_mutex_unlock(0); }
#define reset_buffer(c) do { assert(!locked); resets++; } while (0)
typedef struct {
  int ap2_play_enabled, ap2_immediate_flush_requested;
  uint32_t ap2_immediate_flush_until_sequence_number;
  uint64_t ap2_seek_requested_ns, ap2_packet_seek_ns;
  struct { int inUse, active; uint32_t flushFromSeq, flushUntilSeq; }
      ap2_deferred_flush_requests[1];
} connection;

enum scenario { BACK, FORWARD, DRAIN, WRAP, PAUSED, NORMAL, STALE, DEFERRED, STOPPED, ZERO };
static void replay(enum scenario test) {
  connection state = {.ap2_play_enabled = 1}, *conn = &state;
  int finished = 0, new_audio_block_needed = 1, play_enabled = 1;
  int ap2_immediate_flush_requested = 0, packets_played_in_this_sequence = 8;
  int very_early_packets_signalled = 1, mute = 0;
  uint32_t seq_no = 111, timestamp = test == FORWARD ? 200000 : 10000;
  uint32_t expected_timestamp = test == NORMAL ? timestamp : test == DEFERRED ? timestamp + 1024 : 100000;
  uint32_t first_timestamp_in_this_sequence = 0, payload_ssrc = 1;
  uint64_t blocks_read = 8;
  int delivered = 0, reads = 0;
  resets = 0;
  /* DECLARATIONS */
  for (int tick = 0; tick < 4; tick++) {
    if (test == STOPPED && !tick) conn->ap2_play_enabled = 0;
    /* TRANSITIONS */
    if (new_audio_block_needed) {
      reads++;
      if (tick == 0) {
        // Both control messages can arrive during one blocking TCP read.
        if (test == DEFERRED) {
          conn->ap2_deferred_flush_requests[0].inUse = 1;
          conn->ap2_deferred_flush_requests[0].flushFromSeq = 111;
          conn->ap2_deferred_flush_requests[0].flushUntilSeq = 112;
        } else if (test != STALE && test != NORMAL) {
          conn->ap2_immediate_flush_requested = 1;
          if (test == WRAP) seq_no = 0x7fffff;
          conn->ap2_immediate_flush_until_sequence_number =
              test == WRAP ? 1 : test == DRAIN ? 113 : test == ZERO ? 0 : seq_no;
          if (test == PAUSED) conn->ap2_play_enabled = 0;
        }
      } else {
        seq_no = (seq_no + 1) & 0x7fffff;
        timestamp += 1024;
      }
      new_audio_block_needed = 0;
      blocks_read++;
    }
    /* FLUSH */
    assert(!locked);
    if (!conn->ap2_play_enabled) {
      assert(!play_enabled);
      conn->ap2_play_enabled = 1;
      continue;
    }
    if (new_audio_block_needed || !play_enabled) continue;
    /* TIMESTAMP */
    if (!skip_this_block) delivered++;
    break;
  }
  int seek = test != NORMAL && test != STALE && test != DEFERRED;
  printf("case %d: reset=%d reads=%d delivered=%d\n", test, resets, reads, delivered);
  fflush(stdout);
  assert(delivered == (test != STALE));
  assert(resets == seek);
  assert(reads == ((test == DRAIN || test == WRAP) ? 3 : test == DEFERRED ? 2 : 1));
}
int main(void) {
  for (int mode = BACK; mode <= ZERO; mode++) replay(mode);
  puts("AirPlay 2 seek/resume tests passed");
}
"""

root = Path(sys.argv[1])
src = (root / "ap2_buffered_audio_processor.c").read_text()


def between(start, end):
    a = src.index(start)
    return src[a:src.index(end, a)]


test = harness.replace("/* DECLARATIONS */", between(
    "  int play_enabled = 0;", "  int very_early_packets_signalled").split(";", 1)[1])
test = test.replace("/* TRANSITIONS */", between(
    "  do {\n\n    ", "    // now, if get_next_block").split("do {", 1)[1])
test = test.replace("/* FLUSH */", between(
    "    if (finished == 0) {", "      // now, if the block is not invalidated") + "\n}")
test = test.replace("/* TIMESTAMP */", between(
    "                    int32_t timestamp_difference = 0;", "                    if (skip_this_block == 0)"))
with TemporaryDirectory() as directory:
    source = Path(directory) / "seek.c"
    source.write_text(test)
    exe = source.with_suffix("")
    subprocess.run(["cc", "-I", str(root), str(source), str(root / "utilities/mod23.c"),
                    "-o", str(exe)], check=True)
    subprocess.run([str(exe)], check=True)
