"""Compile the real AP2 buffered loop with deterministic clock, TCP, crypto and player stubs."""
from pathlib import Path
import subprocess
import sys
import tempfile

root = Path(sys.argv[1])
source = (root / "ap2_buffered_audio_processor.c").read_text()
# Keep all of the loop, including the timing gate and the actual queue reader decisions.
helpers = source[source.index('#include <stdint.h>') + len('#include <stdint.h>'):source.index('void addADTStoPacket')]
loop = source[source.index('  unsigned char *payload_pointer = NULL;'):source.index('  } while (finished == 0);')]

player = (root / "player.c").read_text()
start = player.index('        if (resync_requested != 0) {', player.index('static abuf_t *buffer_get_frame('))
resync = player[start:player.index('        if (conn->ab_synced) {', start)]
start = player.index('    if (inframe) {', player.index('    request_resync = 0;'))
history = player[start:player.index('#ifdef CONFIG_METADATA', start)]

stub = r"""
#include <stdint.h>
#include <errno.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <arpa/inet.h>
#include <assert.h>
#include "utilities/mod23.h"
#include "utilities/buffered_read.h"
#define debug(...) ((void)0)
#define debug_print_buffer(...) ((void)0)
#define MAX_DEFERRED_FLUSH_REQUESTS 2
#define SSRC_NONE 0
#define AAC_48000_F24_5P1 2
#define AAC_48000_F24_7P1 3
#define clock_ok 0
#define get_ptp_anchor_local_time_info(...) 1
#define have_ptp_timing_information(c) 1
#define note_ptp_rtp_timestamp(c,t) ((void)0)
#define ssrc_is_recognised(x) ((x)==1)
#define ssrc_is_aac(x) 1
#define get_ssrc_block_length(x) 1024
#define addADTStoPacket(...) ((void)0)
#define prepare_decoding_chain(...) ((void)0)
static int resets;
#define reset_buffer(c) (++resets)
#define pthread_mutex_lock_and_cleanup_push(m) { pthread_mutex_lock(m);
#undef pthread_cleanup_pop
#define pthread_cleanup_pop(x) pthread_mutex_unlock(&conn->flush_mutex); }
typedef struct {
  int ap2_play_enabled, ap2_immediate_flush_requested;
  uint32_t ap2_immediate_flush_until_sequence_number;
  struct { int active, inUse; uint32_t flushFromSeq,flushUntilSeq; }
      ap2_deferred_flush_requests[MAX_DEFERRED_FLUSH_REQUESTS];
  uint32_t input_rate,frames_per_packet;
  ssize_t ap2_audio_buffer_minimum_size;
  void *session_key;
  pthread_mutex_t flush_mutex;
} connection;
static struct { double audio_decoded_buffer_desired_length; } config = {0.75};
static uint64_t now, first_delivery;
static uint32_t base, rate, delivered, last;
static int stale_delivered;
static uint64_t get_absolute_time_in_ns(void) { return now; }
static void advance(unsigned us) {
  now += (uint64_t)us*1000;
  if (now > 16000000000ULL) {
    fprintf(stderr,"playback blocked for six simulated seconds, delivered %u blocks\n",delivered);
    exit(10);
  }
}
#define usleep advance
static int frame_to_local_time(uint32_t t,uint64_t *out,connection *c) {
  *out = 10000000000ULL + (int64_t)(int32_t)(t-base)*1000000000/c->input_rate;
  return 0;
}
static int local_time_to_frame(uint64_t t,uint32_t *out,connection *c) {
  *out = base + (t-10000000000ULL)*c->input_rate/1000000000;
  return 0;
}
static uint32_t nctohl(const void *src) {
  uint32_t val; memcpy(&val,src,4); return ntohl(val);
}
static ssize_t read_mock(buffered_tcp_desc *q,void *dst,size_t count,size_t *left) {
  if(q->buffer_occupancy<count) { *left=0; memset(dst,0,count); return 0; }
  for(size_t i=0;i<count;i++){
    ((char*)dst)[i]=*q->toq++;
    if(q->toq==q->buffer+q->buffer_max_size) q->toq=q->buffer;
  }
  *left=q->buffer_occupancy-=count;
  return count;
}
#define read_sized_block read_mock
#define crypto_aead_chacha20poly1305_ietf_decrypt(dest,len,...) ((*(len)=100),0)
static int put(uint32_t timestamp, uint32_t seq) {
  if(seq==90) return 1024; // last packet of previous track
  if(seq<100) stale_delivered++;
  if(!delivered) first_delivery=now;
  else assert(timestamp-last==1024);
  delivered++; last=timestamp;
  return 1024;
}
#define player_put_packet(ssrc,i,t,ptr,len,mute,gap,conn,seq) put(t,seq)
"""
driver = r"""
static void run(connection *conn, buffered_tcp_desc *buffered_audio) {
  const size_t buffer_packet_size=16384,leading_free_space_length=256;
  unsigned char packet[16384]={0},m[16640]={0};
  /* LOOP */
  } while (finished == 0);
}
static void enqueue(buffered_tcp_desc *q,uint32_t seq,uint32_t ts) {
  unsigned char bytes[100]={0,100};
  uint32_t words[]={htonl(seq),htonl(ts),htonl(1)};
  memcpy(bytes+2,words,12);
  for(int i=0;i<100;i++){
    *q->eoq++=bytes[i];
    if(q->eoq==q->buffer+q->buffer_max_size) q->eoq=q->buffer;
    q->buffer_occupancy++;
  }
}
static void lookahead(void) {
  char ring[512];
  buffered_tcp_desc q={.buffer=ring,.buffer_max_size=sizeof ring,
     .toq=ring+509,.eoq=ring+509,.mutex=PTHREAD_MUTEX_INITIALIZER};
  enqueue(&q,0x7fffff,12000);
  assert(!ap2_find_resume(&q,10000,44100));
  enqueue(&q,0,13024);
  q.buffer_occupancy--; // incomplete second block
  assert(!ap2_find_resume(&q,10000,44100));
  q.buffer_occupancy++;
  assert(ap2_find_resume(&q,10000,44100)==1); // RTP sequence wrap
  assert(!ap2_find_resume(&q,15000,44100)); // already expired
  ring[510]=1; // malformed length across the ring boundary
  assert(!ap2_find_resume(&q,10000,44100));
  assert(q.toq==ring+509 && q.buffer_occupancy==200);
  pthread_mutex_destroy(&q.mutex);
}
#define CONFIG_AIRPLAY_2 1
#define CONFIG_FFMPEG 1
enum { ap_2=2, buffered_stream=3 };
static void player_test(int buffered, int first, int gap) {
  struct {
    int airplay_type, airplay_stream_type, ab_buffering, first_packet_timestamp;
    int first_packet_time_to_play, sync_samples_index, sync_samples_count;
  } data={ap_2, buffered?buffered_stream:0,0,123,1000,12,40}, *conn=&data;
  struct { int timestamp, timestamp_gap; } frame={first?123:456,gap}, *inframe=&frame;
  int resync_requested=1, output_device_has_been_primed=0;
  int sync_error_out_of_bounds=1, frames_to_skip=64, skipping_frames_at_start_of_play=1;
  int frames_previously_retained_in_the_resampler=32;
  for(int wake=0;wake<4;wake++){
    /* RESYNC */
    assert(conn->first_packet_timestamp==((wake && buffered)?123:0));
    conn->first_packet_timestamp=123;
  }
  assert(output_device_has_been_primed);
  /* HISTORY */
  }
  if(buffered && (first || gap)){
    assert(!conn->sync_samples_index && !conn->sync_samples_count && !sync_error_out_of_bounds);
    assert(!frames_to_skip && !skipping_frames_at_start_of_play && !frames_previously_retained_in_the_resampler);
  } else {
    assert(conn->sync_samples_index==12 && conn->sync_samples_count==40 && frames_to_skip==64);
  }
}
enum mode { FUTURE, LATE_FLUSH, SCHEDULED, BACKWARD, WRAPPED_FLUSH, CONTINUOUS };
static void simulate(enum mode scenario, uint32_t hz) {
  resets=0; rate=hz; base=UINT32_MAX-12345; now=10000000000ULL;
  delivered=0; stale_delivered=0; first_delivery=0;
  char ring[32768];
  buffered_tcp_desc q={.buffer=ring,.buffer_max_size=sizeof ring,
     .toq=ring+sizeof ring-106,.eoq=ring+sizeof ring-106,.mutex=PTHREAD_MUTEX_INITIALIZER};
  connection c={.ap2_play_enabled=1,.input_rate=rate,.frames_per_packet=1024,
     .session_key=&q,.flush_mutex=PTHREAD_MUTEX_INITIALIZER};
  uint32_t start=base+rate/2;
  if(scenario==FUTURE || scenario==LATE_FLUSH) {
    for(int i=0;i<8;i++) enqueue(&q,92+i,base+111*rate+751+i*1024);
    if(scenario==LATE_FLUSH){
      c.ap2_deferred_flush_requests[0].inUse=1;
      c.ap2_deferred_flush_requests[0].flushFromSeq=89;
      c.ap2_deferred_flush_requests[0].flushUntilSeq=100;
    }
  }
  if(scenario==BACKWARD) {
    enqueue(&q,90,start+rate/4);
    c.ap2_deferred_flush_requests[0].inUse=1;
    c.ap2_deferred_flush_requests[0].flushFromSeq=91;
    c.ap2_deferred_flush_requests[0].flushUntilSeq=100;
    enqueue(&q,91,start+rate/4+1024);
  }
  if(scenario==WRAPPED_FLUSH) {
    c.ap2_deferred_flush_requests[0].inUse=1;
    c.ap2_deferred_flush_requests[0].flushFromSeq=0x7ffffd;
    c.ap2_deferred_flush_requests[0].flushUntilSeq=100;
    enqueue(&q,0x7fffff,start-2048);
    enqueue(&q,0,start-1024);
  }
  if(scenario==SCHEDULED) start=base+3*rate;
  for(int i=0;i<150;i++) enqueue(&q,100+i,start+i*1024);
  run(&c,&q);
  assert(delivered==150 && !stale_delivered);
  assert(resets==1+(scenario==BACKWARD));
  assert(!c.ap2_deferred_flush_requests[0].inUse);
  if(scenario==SCHEDULED) assert(first_delivery>12000000000ULL);
  else assert(first_delivery<10200000000ULL);
  assert(now-first_delivery>2500000000ULL);
  pthread_mutex_destroy(&c.flush_mutex); pthread_mutex_destroy(&q.mutex);
  printf("rate=%u scenario=%d delivered=%u\n",rate,scenario,delivered);
}
int main(void) {
  lookahead();
  player_test(1,1,0); player_test(1,0,0); player_test(1,0,1024); player_test(0,1,0);
  for(int i=0;i<=CONTINUOUS;i++) {
    simulate(i,44100); simulate(i,48000);
  }
  puts("AP2 sustained playback simulations passed");
}
"""
with tempfile.TemporaryDirectory() as tmp:
    test = Path(tmp) / "buffered.c"
    test.write_text(stub + helpers + driver.replace("/* LOOP */", loop)
                    .replace("/* RESYNC */", resync).replace("/* HISTORY */", history))
    exe = test.with_suffix("")
    subprocess.run(["cc", "-I", str(root), "-pthread", str(test), str(root / "utilities/mod23.c"),
                    "-o", str(exe)], check=True)
    subprocess.run([str(exe)],check=True,timeout=10)
