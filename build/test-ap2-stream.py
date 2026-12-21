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

rtp = (root / "rtp.c").read_text()
clock = rtp[rtp.index("static const int64_t ap2_reference_rebasing_threshold_seconds"):
            rtp.index("void rtp_ap2_control_handler_cleanup_handler(")]
player = (root / "player.c").read_text()
start = player.index('        if (resync_requested != 0) {', player.index('static abuf_t *buffer_get_frame('))
resync = player[start:player.index('        if (conn->ab_synced) {', start)]
start = player.index('    if (inframe) {', player.index('    request_resync = 0;'))
history = player[start:player.index('#ifdef CONFIG_METADATA', start)]

signal_start = player.index("static int seek_pcm_signal(")
signal_probe = player[signal_start:player.index("#endif", signal_start)]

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
#define debug_conn(...) ((void)0)
#define debug_print_buffer(...) ((void)0)
#define MAX_DEFERRED_FLUSH_REQUESTS 2
#define SSRC_NONE 0
#define AAC_48000_F24_5P1 2
#define AAC_48000_F24_7P1 3
#define warn(...) ((void)0)
enum { ap_2=2, buffered_stream=3 };
typedef enum { clock_ok,clock_not_ready,clock_service_unavailable,clock_access_error,
  clock_data_unavailable,clock_no_master,clock_no_anchor_info,clock_version_mismatch,
  clock_not_synchronised,clock_not_valid } clock_status_t;
#define ssrc_is_recognised(x) ((x)==1)
#define ssrc_is_aac(x) 1
#define get_ssrc_block_length(x) 1024
#define addADTStoPacket(...) ((void)0)
#define prepare_decoding_chain(...) ((void)0)
static int resets;
#define reset_buffer(c) (++resets)
#undef pthread_cleanup_push
#define pthread_cleanup_push(f,m) { pthread_mutex_t *cleanup=(m);
#define pthread_mutex_lock_and_cleanup_push(m) { pthread_mutex_lock(m); pthread_mutex_t *cleanup=(m);
#undef pthread_cleanup_pop
#define pthread_cleanup_pop(x) pthread_mutex_unlock(cleanup); }
typedef struct {
  int ap2_play_enabled, ap2_immediate_flush_requested;
  uint32_t ap2_immediate_flush_until_sequence_number;
  struct { int active, inUse; uint32_t flushFromSeq,flushUntilSeq; }
      ap2_deferred_flush_requests[MAX_DEFERRED_FLUSH_REQUESTS];
  uint32_t input_rate,frames_per_packet;
  ssize_t ap2_audio_buffer_minimum_size;
  void *session_key;
  uint64_t ap2_anchor_generation, ap2_seek_requested_ns, ap2_packet_seek_ns, last_anchor_local_time;
  uint32_t ap2_immediate_flush_until_rtp_timestamp, ap2_seek_shift;
  int ap2_seek_has_target, anchor_remote_info_is_valid;
  uint64_t anchor_clock, anchor_time, last_anchor_validity_start_time, anchor_rtptime_extended;
  uint64_t last_anchor_rtptime_extended, rtp_timestamp_extension_reference;
  uint32_t anchor_rtptime, last_anchor_rtptime;
  int airplay_stream_type, rtp_timestamp_extension_reference_is_valid;
  clock_status_t clock_status;
  pthread_mutex_t flush_mutex, reference_time_mutex;
} connection;
typedef connection rtsp_conn_info;
static struct output { const char *name; } backend = {"alsa"};
static struct {
  double audio_decoded_buffer_desired_length, audio_backend_latency_offset;
  struct output *output;
} config = {.audio_decoded_buffer_desired_length=0.75,.output=&backend};
static uint64_t now, first_delivery;
static uint32_t base, rate, delivered, last;
static connection *active;
static int second_seek, bad_auth;
static uint32_t second_target;
static uint64_t second_at;
static uint64_t largest_gap, last_put;
static uint32_t expected_first_seq;
static uint64_t first_due;
static int trace_active, rotate_anchor, replace_on_read;
static uint64_t replacement_time, resume_time;
static int hold_on_read, scheduled_resume;
static unsigned stamped;
static int stale_delivered;
static uint64_t get_absolute_time_in_ns(void) { return now; }
static int ptp_get_clock_info(uint64_t *id,uint64_t *sample,uint64_t *offset,
                              int64_t *change,uint64_t *master) {
  // Simulate an update during the final clock read, while the RTP lock is held.
  if(rotate_anchor && active && now-active->ap2_seek_requested_ns>260000000ULL &&
     !--rotate_anchor) active->ap2_anchor_generation++;
  *id=1;
  if(sample) *sample=now;
  if(offset) *offset=0;
  if(change) *change=0;
  if(master) *master=0;
  return clock_ok;
}
/* PTP */
#define frame_to_local_time frame_to_ptp_local_time
#define local_time_to_frame local_ptp_time_to_frame
static void advance(unsigned us) {
  now += (uint64_t)us*1000;
  if(resume_time && now>=resume_time) {
    if(scheduled_resume) set_ptp_anchor_info(active,1,base+rate,resume_time+1000000000ULL);
    else set_ptp_anchor_info(active,1,base,resume_time);
    active->ap2_play_enabled=1;
    resume_time=0;
  }
  if(second_seek && now>=second_at) {
    second_seek=0;
    active->ap2_seek_requested_ns=now;
    active->ap2_immediate_flush_requested=1;
    active->ap2_immediate_flush_until_sequence_number=100;
    active->ap2_immediate_flush_until_rtp_timestamp=second_target;
    reset_ptp_anchor_info(active);
    set_ptp_anchor_info(active,1,base,now);
  }
  if (now > (trace_active ? 200000000000ULL : 16000000000ULL)) {
    fprintf(stderr,"playback exceeded simulation time limit, delivered %u blocks\n",delivered);
    exit(10);
  }
}
#define usleep advance
static uint32_t nctohl(const void *src) {
  uint32_t val; memcpy(&val,src,4); return ntohl(val);
}
static ssize_t read_mock(buffered_tcp_desc *q,void *dst,size_t count,size_t *left) {
  if(q->buffer_occupancy<count) { *left=0; memset(dst,0,count); return 0; }
  for(size_t i=0;i<count;i++){
    ((char*)dst)[i]=*q->toq++;
    if(q->toq==q->buffer+q->buffer_max_size) q->toq=q->buffer;
  }
  if(count>=12 && hold_on_read && !--hold_on_read) {
    // The reader was already inside a blocking read when RTSP paused.
    active->ap2_play_enabled=0;
    reset_ptp_anchor_info(active);
    resume_time=replacement_time;
  }
  // A new rate anchor can arrive during the read of the first usable
  // audio, after earlier audio headers have already passed the flush point.
  if(count>=12 && replace_on_read && (nctohl(dst)&0x7fffff)==expected_first_seq) {
    replace_on_read=0;
    set_ptp_anchor_info(active,1,base,replacement_time);
  }
  *left=q->buffer_occupancy-=count;
  return count;
}
#define read_sized_block read_mock
#define crypto_aead_chacha20poly1305_ietf_decrypt(dest,len,...) ((*(len)=100),bad_auth ? -1 : 0)
static int put(uint32_t timestamp, uint32_t seq) {
  if(trace_active) {
    if(!delivered) {
      assert(seq==expected_first_seq);
      assert(frame_to_local_time(timestamp,&first_due,active)==0);
    }
  } else {
    if(seq==90) return 1024; // last packet of previous track
    if(seq<100) stale_delivered++;
  }
  if(!delivered) first_delivery=now;
  else {
    assert(timestamp-last==1024);
    if(now-last_put>largest_gap) largest_gap=now-last_put;
  }
  last_put=now;
  delivered++; last=timestamp;
  return 1024;
}
static int put_audio(uint32_t ts, uint32_t seq, connection *c, int muted) {
  if(trace_active && !muted && c->ap2_packet_seek_ns) {
    assert(c->ap2_packet_seek_ns==c->ap2_seek_requested_ns);
    stamped++;
  }
  return put(ts,seq);
}
#define player_put_packet(ssrc,i,t,ptr,len,mute,gap,conn,seq) put_audio(t,seq,conn,mute)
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
typedef enum {
  SPS_FORMAT_S16, SPS_FORMAT_S16_LE, SPS_FORMAT_S16_BE, SPS_FORMAT_S24_3LE,
  SPS_FORMAT_S24_3BE, SPS_FORMAT_S24, SPS_FORMAT_S24_LE, SPS_FORMAT_S24_BE,
  SPS_FORMAT_S32, SPS_FORMAT_S32_LE, SPS_FORMAT_S32_BE
} sps_format_t;
static size_t sps_format_sample_size(sps_format_t f) {
  return f<=SPS_FORMAT_S16_BE?2:f<=SPS_FORMAT_S24_3BE?3:4;
}
#define CHANNELS_FROM_ENCODED_FORMAT(x) 2
#define FORMAT_FROM_ENCODED_FORMAT(x) SPS_FORMAT_S16
/* SIGNAL PROBE */
static void output_test(void) {
  uint8_t pcm[8]={0};
  for(int i=SPS_FORMAT_S16;i<=SPS_FORMAT_S32_BE;i++) {
    memset(pcm,0,sizeof pcm);
    assert(!seek_pcm_signal(pcm,2,i));
    memset(pcm,0x20,sizeof pcm);
    assert(seek_pcm_signal(pcm,2,i)==1);
  }
  uint64_t pending=0;
  int16_t block[]={1,-1,-1024,0};
  now=1000000000ULL;
  report_seek_output(now,&pending,block,2,1,0); // accepted only the quiet part
  assert(pending==now);
  report_seek_output(0,&pending,block,2,2,1);
  report_seek_output(0,&pending,block,2,-EPIPE,0);
  report_seek_output(0,&pending,block,2,0,0);
  assert(pending==now);
  report_seek_output(0,&pending,block,2,2,0);
  assert(!pending);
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
static void player_test(int buffered, int first, int gap) {
  struct {
    int airplay_type, airplay_stream_type, ab_buffering, first_packet_timestamp;
    int first_packet_time_to_play, sync_samples_index, sync_samples_count;
  } data={ap_2, buffered?buffered_stream:0,0,123,1000,12,40}, *conn=&data;
  struct { int timestamp, timestamp_gap; uint64_t seek_requested_ns; } frame={first?123:456,gap}, *inframe=&frame;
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
// After an immediate flush the sender can supply a new RTP range while
// the clock still maps the first authenticated block many seconds ahead.
enum seek_case { SINGLE, DOUBLE, DELAYED, WRONG_ENDPOINT, FUTURE_ANCHOR, NO_FLUSH, BAD_AUTH };
static void seek_test(int mode, uint32_t hz, double lead) {
  rate=hz; now=10000000000ULL; base=UINT32_MAX-12345;
  delivered=stale_delivered=resets=second_seek=bad_auth=0;
  largest_gap=last_put=first_delivery=0;
  char ring[32768];
  buffered_tcp_desc q={.buffer=ring,.buffer_max_size=sizeof ring,
     .toq=ring+sizeof ring-106,.eoq=ring+sizeof ring-106,.mutex=PTHREAD_MUTEX_INITIALIZER};
  uint32_t start=base+(uint32_t)(lead*rate);
  connection c={.ap2_play_enabled=1,.input_rate=rate,.frames_per_packet=1024,
     .session_key=&q,.flush_mutex=PTHREAD_MUTEX_INITIALIZER,.reference_time_mutex=PTHREAD_MUTEX_INITIALIZER,
     .ap2_immediate_flush_requested=mode!=NO_FLUSH,.ap2_seek_requested_ns=now,
     .ap2_immediate_flush_until_sequence_number=100,.ap2_seek_has_target=1,
     .ap2_immediate_flush_until_rtp_timestamp=start,.anchor_remote_info_is_valid=1,
     .last_anchor_local_time=now};
  active=&c;
  if(mode==WRONG_ENDPOINT) c.ap2_immediate_flush_until_rtp_timestamp+=rate*4;
  c.airplay_stream_type=buffered_stream;
  if(mode==FUTURE_ANCHOR) set_ptp_anchor_info(&c,1,start,now+3000000000ULL);
  else set_ptp_anchor_info(&c,1,base,now);
  if(mode==BAD_AUTH) bad_auth=1;
  if(mode==DOUBLE || mode==DELAYED) {
    c.ap2_immediate_flush_until_sequence_number=99;
    c.ap2_immediate_flush_until_rtp_timestamp=start+rate*8;
    enqueue(&q,99,start+rate*8);
    second_seek=1; second_target=start;
    second_at=now+(mode==DOUBLE?80000000ULL:400000000ULL);
  }
  for(int i=0;i<150;i++) enqueue(&q,100+i,start+i*1024);
  run(&c,&q);
  assert(!second_seek && !stale_delivered);
  assert(delivered==(mode==BAD_AUTH?0:150));
  if(mode<=DELAYED) {
    assert(first_delivery-c.ap2_seek_requested_ns<500000000ULL);
    assert(largest_gap<50000000ULL);
    assert(now-first_delivery>2500000000ULL);
    assert(c.ap2_seek_shift!=0);
    assert(c.anchor_rtptime==base);
    uint32_t frame=0;
    assert(local_time_to_frame(now,&frame,&c)==0);
    uint64_t mapped=0;
    assert(frame_to_local_time(frame,&mapped,&c)==0 && now-mapped<25000);
    uint32_t correction=c.ap2_seek_shift;
    set_ptp_anchor_info(&c,c.anchor_clock,c.anchor_rtptime,c.anchor_time);
    assert(c.ap2_seek_shift==correction);
    set_ptp_anchor_info(&c,1,last,now);
    assert(!c.ap2_seek_shift && frame_to_local_time(last,&mapped,&c)==0 && mapped==now);
    c.ap2_seek_shift=123;
    reset_ptp_anchor_info(&c);
    assert(!c.ap2_seek_shift && !have_ptp_timing_information(&c));
    printf("seek mode=%d rate=%u lead=%.3f first=%.1fms frames=%u\n",mode,hz,lead,
           (first_delivery-c.ap2_seek_requested_ns)/1e6,delivered);
  } else {
    assert(!c.ap2_seek_shift);
    if(mode!=BAD_AUTH) assert(first_delivery>12000000000ULL);
  }
  pthread_mutex_destroy(&q.mutex); pthread_mutex_destroy(&c.reference_time_mutex);
  pthread_mutex_destroy(&c.flush_mutex); active=NULL;
}
// Reproduce endpoint / first-audio sequence offsets observed after FLUSHBUFFERED.
// Packet timestamps were not logged. Exercise both marker and audio spacing,
// plus a target close to the clock rather than to the queued stream.
enum trace_type { MARKERS, AUDIO, CLOCK_TARGET, PAST_ANCHOR, RENEWED,
                  WRONG_TS, TOO_FAR, SCHEDULED_START, MISSING_TARGET };
static void trace_test(uint32_t endpoint, uint32_t target, unsigned advance_by,
                       uint32_t hz, double lead, unsigned enable_ms, enum trace_type kind) {
  rate=hz; trace_active=1;
  now=10000000000ULL;
  delivered=stale_delivered=resets=second_seek=bad_auth=0;
  largest_gap=last_put=first_delivery=first_due=0;
  char ring[32768];
  buffered_tcp_desc q={.buffer=ring,.buffer_max_size=sizeof ring,
     .toq=ring+sizeof ring-105,.eoq=ring+sizeof ring-105,.mutex=PTHREAD_MUTEX_INITIALIZER};
  connection c={.ap2_play_enabled=1,.input_rate=hz,.frames_per_packet=1024,
     .session_key=&q,.flush_mutex=PTHREAD_MUTEX_INITIALIZER,.reference_time_mutex=PTHREAD_MUTEX_INITIALIZER,
     .ap2_immediate_flush_requested=1,.ap2_seek_requested_ns=now,
     .ap2_immediate_flush_until_sequence_number=endpoint,.ap2_seek_has_target=1,
     .ap2_immediate_flush_until_rtp_timestamp=target,.airplay_stream_type=buffered_stream};
  active=&c;
  expected_first_seq=(endpoint+advance_by)&0x7fffff;
  if(kind==MISSING_TARGET) c.ap2_seek_has_target=0;
  if(kind==RENEWED) rotate_anchor=3; // presentation time, queue scan, alignment
  uint32_t start=target+(kind==AUDIO?advance_by*1024:0);
  if(kind==CLOCK_TARGET) start=target+(uint32_t)(lead*hz);
  if(kind==WRONG_TS) start=target+4*hz;
  base=start-(uint32_t)(lead*hz);
  now+=(uint64_t)enable_ms*1000000;
  if(kind==PAST_ANCHOR) set_ptp_anchor_info(&c,1,base-10*hz,now-10000000000ULL);
  else if(kind==SCHEDULED_START) set_ptp_anchor_info(&c,1,start,now+(uint64_t)(lead*1e9));
  else set_ptp_anchor_info(&c,1,base,now);
  if(kind==MARKERS) {
    for(unsigned i=0;i<advance_by;i++){
      char *header=q.eoq;
      enqueue(&q,(endpoint+i)&0x7fffff,target);
      // A control block advances the sequence without supplying playable audio.
      for(int j=10;j<14;j++) ring[(header-ring+j)%sizeof ring]=0;
    }
  }
  for(int i=0;i<150;i++) enqueue(&q,(expected_first_seq+i)&0x7fffff,start+i*1024);
  run(&c,&q);
  assert(delivered==150 && largest_gap<50000000ULL && now-first_delivery>2500000000ULL);
  double wait=(first_delivery-c.ap2_seek_requested_ns)/1e6;
  double due=(first_due-c.ap2_seek_requested_ns)/1e6;
  printf("trace kind=%d endpoint=%u first=%u lead=%.3f rate=%u decode=%.1fms due=%.1fms\n",
         kind,endpoint,expected_first_seq,lead,hz,wait,due);
  fflush(stdout);
  if(kind<=RENEWED) {
    assert(!rotate_anchor);
    assert(wait<500 && due<800 && due>=wait+240 && c.ap2_seek_shift!=0);
  } else {
    assert(wait>2000 && !c.ap2_seek_shift);
  }
  pthread_mutex_destroy(&q.mutex); pthread_mutex_destroy(&c.reference_time_mutex);
  pthread_mutex_destroy(&c.flush_mutex); active=NULL; trace_active=0;
}
// FLUSHBUFFERED may describe the end of the old RTP timeline, while
// audio at or just after the endpoint starts a new RTP range. Keep the measured
// timing offsets but use synthetic sequence numbers and timestamps in CI.
enum restart { RESET_OK, MARKER_RESET, DRAINED_RESET, LATE_RESET, MIXED_RESET, PRIMED_RESET,
               HELD_RESET, OFFSET, OLD_CLOCK, SCHEDULED_RESET, STALE_REQUEST,
               CONTINUATION, NO_TARGET, BAD_MAC, OLD_AUDIO, HELD_OLD, HELD_FUTURE, HELD_WAIT, OUT_OF_RANGE };
static void restart_test(uint32_t hz, uint32_t target, uint32_t start, double lead,
                         unsigned enable_ms, unsigned arrival_ms, enum restart mode, unsigned offset) {
  rate=hz; trace_active=1; now=10000000000ULL;
  delivered=stale_delivered=resets=second_seek=0;
  stamped=0; bad_auth=mode==BAD_MAC;
  largest_gap=last_put=first_delivery=first_due=0;
  char ring[32768];
  buffered_tcp_desc q={.buffer=ring,.buffer_max_size=sizeof ring,
     .toq=ring+sizeof ring-105,.eoq=ring+sizeof ring-105,.mutex=PTHREAD_MUTEX_INITIALIZER};
  uint32_t endpoint=0x7fffff;
  expected_first_seq=(endpoint+offset)&0x7fffff;
  connection c={.ap2_play_enabled=1,.input_rate=hz,.frames_per_packet=1024,
     .session_key=&q,.flush_mutex=PTHREAD_MUTEX_INITIALIZER,.reference_time_mutex=PTHREAD_MUTEX_INITIALIZER,
     .ap2_immediate_flush_requested=1,.ap2_seek_requested_ns=now,
     .ap2_immediate_flush_until_sequence_number=endpoint,
     .ap2_seek_has_target=mode!=NO_TARGET,.ap2_immediate_flush_until_rtp_timestamp=target,
     .airplay_stream_type=buffered_stream};
  active=&c;
  if(mode==STALE_REQUEST) c.ap2_seek_requested_ns-=3000000000ULL;
  now+=(uint64_t)arrival_ms*1000000;
  int held=mode==HELD_RESET || mode==HELD_OLD || mode==HELD_FUTURE || mode==HELD_WAIT;
  base=start-(uint32_t)(hz*(lead+(held?0:(arrival_ms-enable_ms)*.001)));
  uint64_t anchor=10000000000ULL+(uint64_t)enable_ms*1000000;
  int audio_prefix = mode==LATE_RESET || mode==PRIMED_RESET ||
                     mode==MIXED_RESET || mode==OLD_AUDIO;
  if(held) {
    scheduled_resume=mode==HELD_FUTURE;
    hold_on_read=mode==HELD_OLD ? 2 : 1;
    replacement_time=anchor;
    set_ptp_anchor_info(&c,1,base,now);
  } else if(audio_prefix) {
    replace_on_read=1;
    replacement_time=anchor;
    set_ptp_anchor_info(&c,1,start+hz,anchor);
  } else if(mode==OLD_CLOCK) set_ptp_anchor_info(&c,1,base-10*hz,anchor-10000000000ULL);
  else if(mode==SCHEDULED_RESET) set_ptp_anchor_info(&c,1,base+hz,anchor+1000000000ULL);
  else set_ptp_anchor_info(&c,1,base,anchor);
  // Supply old buffered audio up to (but excluding) the requested sequence.
  if(mode==HELD_OLD) enqueue(&q,endpoint-1,start-1024);
  if(!held && mode!=OFFSET && mode!=MARKER_RESET && mode!=MIXED_RESET)
    enqueue(&q,endpoint-1,mode==OLD_AUDIO?start-(offset+1)*1024:
            (mode==CONTINUATION?start:target)-1024);
  if(!held && mode!=OFFSET && mode!=DRAINED_RESET) {
    for(unsigned j=0;j<offset;j++) {
      if(audio_prefix && (mode!=MIXED_RESET || j)) {
        enqueue(&q,(endpoint+j)&0x7fffff,start-(offset-j)*1024-(mode==LATE_RESET?hz:0));
        continue;
      }
      char *header=q.eoq;
      enqueue(&q,(endpoint+j)&0x7fffff,j?start-1024:target);
      for(int k=10;k<14;k++) ring[(header-ring+k)%sizeof ring]=0;
    }
  }
  for(int i=0;i<150;i++) enqueue(&q,(expected_first_seq+i)&0x7fffff,start+i*1024);
  run(&c,&q);
  double wait=(first_delivery-c.ap2_seek_requested_ns)/1e6;
  double due=(first_due-c.ap2_seek_requested_ns)/1e6;
  assert(!c.ap2_packet_seek_ns && stamped==(mode==BAD_MAC ? 0 : 1));
  if(mode==BAD_MAC) assert(!delivered && !c.ap2_seek_shift);
  else {
    assert(delivered==150 && largest_gap<50000000ULL);
    assert(!replace_on_read);
    assert(!hold_on_read && !resume_time);
    if(mode<=HELD_RESET) {
      printf("restart rate=%u offset=%u lead=%.3f first=%.1fms due=%.1fms\n",hz,offset,lead,wait,due);
      fflush(stdout);
      if(held) assert(wait>=enable_ms && wait<enable_ms+250 && due<enable_ms+500);
      else assert(wait<500 && due<800);
      assert(due>=wait+240 && c.ap2_seek_shift);
    } else assert(wait>(lead-1)*1000 && !c.ap2_seek_shift);
  }
  bad_auth=trace_active=0; active=NULL;
  pthread_mutex_destroy(&q.mutex); pthread_mutex_destroy(&c.reference_time_mutex);
  pthread_mutex_destroy(&c.flush_mutex);
}
enum mode { FUTURE, LATE_FLUSH, SCHEDULED, BACKWARD, WRAPPED_FLUSH, CONTINUOUS };
static void simulate(enum mode scenario, uint32_t hz) {
  resets=0; rate=hz; base=UINT32_MAX-12345; now=10000000000ULL;
  delivered=0; stale_delivered=0; first_delivery=0;
  char ring[32768];
  buffered_tcp_desc q={.buffer=ring,.buffer_max_size=sizeof ring,
     .toq=ring+sizeof ring-106,.eoq=ring+sizeof ring-106,.mutex=PTHREAD_MUTEX_INITIALIZER};
  connection c={.ap2_play_enabled=1,.input_rate=rate,.frames_per_packet=1024,
     .session_key=&q,.flush_mutex=PTHREAD_MUTEX_INITIALIZER,.reference_time_mutex=PTHREAD_MUTEX_INITIALIZER};
  set_ptp_anchor_info(&c,1,base,now);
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
  pthread_mutex_destroy(&c.reference_time_mutex);
  pthread_mutex_destroy(&c.flush_mutex); pthread_mutex_destroy(&q.mutex);
  printf("rate=%u scenario=%d delivered=%u\n",rate,scenario,delivered);
}
int main(void) {
  output_test();
  lookahead();
  player_test(1,1,0); player_test(1,0,0); player_test(1,0,1024); player_test(0,1,0);
  for(int i=0;i<=CONTINUOUS;i++) {
    simulate(i,44100); simulate(i,48000);
  }
  double leads[]={11.553316,14.890834,28.136413,28.793765,30.978411};
  for(int k=0;k<2;k++){
    uint32_t hz=k?48000:44100;
    for(int mode=SINGLE;mode<=DELAYED;mode++)
      for(unsigned i=0;i<sizeof leads/sizeof *leads;i++) seek_test(mode,hz,leads[i]);
    for(int mode=WRONG_ENDPOINT;mode<=BAD_AUTH;mode++) seek_test(mode,hz,3.0);
  }
  for(unsigned hz=44100;hz<=48000;hz+=3900) {
    // Audio arrived before resume, already one block beyond flushUntilSeq.
    restart_test(hz,1650000000U,2890000000U,2.482908,146,66,HELD_RESET,1);
    restart_test(hz,2890000000U,114000000U,1.948226,217,180,HELD_RESET,1);
    restart_test(hz,3910000000U,3800000U,3.929729,546,147,HELD_RESET,1);
    restart_test(hz,4230000000U,2590000000U,3.523947,45,27,HELD_RESET,1);
    restart_test(hz,9900000U,3330000000U,1.766449,73,119,MARKER_RESET,1);
    restart_test(hz,1100000000U,544000000U,1.948226,217,180,HELD_OLD,1);
    restart_test(hz,1100000000U,544000000U,1.948226,217,180,HELD_FUTURE,1);
    restart_test(hz,1100000000U,544000000U,1.948226,217,180,HELD_WAIT,3);
    restart_test(hz,1100000000U,1100000000U-20*hz,1.948226,217,180,HELD_WAIT,1);
    restart_test(hz,1100000000U,544000000U,1.050000,217,180,HELD_WAIT,1);
    restart_test(hz,3000000000U,1350000000U,6.594155,90,97,RESET_OK,0);
    restart_test(hz,3700000000U,1075000000U,7.437594,81,101,RESET_OK,0);
    restart_test(hz,1100000000U,544000000U,4.861804,85,104,RESET_OK,0);
    restart_test(hz,3980000000U,2186000000U,122.256812,113,130,MARKER_RESET,2);
    restart_test(hz,689000000U,1232000000U,123.463987,120,133,DRAINED_RESET,2);
    restart_test(hz,1830000000U,312000000U,3.124046,78,95,LATE_RESET,1);
    restart_test(hz,317000000U,3901000000U,4.354823,115,119,MIXED_RESET,2);
    restart_test(hz,317000000U,3901000000U,4.354823,115,119,PRIMED_RESET,2);
    restart_test(hz,3350000000U,3341949222U,2.877385,84,91,RESET_OK,0);
    for(unsigned offset=1;offset<=2;offset++) {
      restart_test(hz,1100000000U,544000000U,4.861804,85,104,OLD_AUDIO,offset);
      restart_test(hz,3600000000U,3065000000U,5.064852,112,113,MARKER_RESET,offset);
      restart_test(hz,3080000000U,2093000000U,3.722156,154,171,DRAINED_RESET,offset);
      restart_test(hz,1100000000U,544000000U,4.861804,85,104,OFFSET,offset);
    }
    for(unsigned offset=0;offset<=2;offset++)
      for(int mode=OLD_CLOCK;mode<=BAD_MAC;mode++)
        restart_test(hz,1100000000U,544000000U,4.861804,85,104,mode,offset);
    restart_test(hz,1100000000U,544000000U,4.861804,85,104,OUT_OF_RANGE,3);
    // A smaller mismatch or a start more than three minutes ahead must wait.
    restart_test(hz,1100000000U,1100000000U-60*hz,4.861804,85,104,OUT_OF_RANGE,0);
    restart_test(hz,1100000000U,1100000000U-30*hz,4.861804,85,104,OUT_OF_RANGE,0);
    restart_test(hz,1100000000U,544000000U,182.0,85,104,OUT_OF_RANGE,0);
    for(int kind=MARKERS;kind<=PAST_ANCHOR;kind++) {
      trace_test(5394371,2549485347U,2,hz,6.622135,118,kind);
      trace_test(953154,3952210943U,2,hz,8.090790,113,kind);
      trace_test(620179,1882980613U,2,hz,142.828961,205,kind);
      trace_test(959485,2158694152U,0,hz,18.187013,65,kind);
      trace_test(0x7fffff,UINT32_MAX-500,2,hz,8.090790,113,kind);
    }
    trace_test(953154,3952210943U,2,hz,8.090790,113,RENEWED);
    trace_test(100,90000,2,hz,8.090790,113,MISSING_TARGET);
    trace_test(100,90000,2,hz,8.090790,113,WRONG_TS);
    trace_test(100,90000,3,hz,8.090790,113,TOO_FAR);
    trace_test(100,90000,2,hz,8.090790,113,SCHEDULED_START);
  }
  puts("AP2 sustained playback simulations passed");
}
"""
with tempfile.TemporaryDirectory() as tmp:
    test = Path(tmp) / "buffered.c"
    test.write_text(stub.replace("/* PTP */", clock) + helpers + driver.replace("/* LOOP */", loop)
                    .replace("/* SIGNAL PROBE */", signal_probe)
                    .replace("/* RESYNC */", resync).replace("/* HISTORY */", history))
    exe = test.with_suffix("")
    subprocess.run(["cc", "-I", str(root), "-pthread", str(test), str(root / "utilities/mod23.c"),
                    "-o", str(exe)], check=True)
    subprocess.run([str(exe)],check=True,timeout=10)
