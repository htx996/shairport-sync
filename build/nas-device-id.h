/* Container identity persistence. Included only by the fork's Docker build. */
#include <errno.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <unistd.h>

static int sps_load_device_id(const char *path, uint8_t *id) {
  FILE *file = fopen(path, "r");
  if (!file)
    return 0;

  unsigned char saved[6];
  char end;
  int parsed = fscanf(file, "%2hhx:%2hhx:%2hhx:%2hhx:%2hhx:%2hhx%c", &saved[0], &saved[1],
                      &saved[2], &saved[3], &saved[4], &saved[5], &end);
  int valid = (parsed == 6 || (parsed == 7 && end == '\n')) && fgetc(file) == EOF;
  fclose(file);
  if (!valid)
    die("Invalid container AirPlay device ID in %s", path);

  memcpy(id, saved, sizeof(saved));
  return 1;
}

static void sps_set_device_id(uint8_t *id) {
  const char *path = getenv("SPS_DEVICE_ID_FILE");
  if (path && *path && sps_load_device_id(path, id))
    return;

  if (get_device_id(id, 6) != 0 || !path || !*path)
    return;

  /* Publish the first complete record, including when two launches race. */
  char *temp = NULL;
  if (asprintf(&temp, "%s.XXXXXX", path) < 0)
    die("Cannot allocate a temporary name for the AirPlay device ID");

  int fd = mkstemp(temp);
  if (fd < 0) {
    warn("Could not persist the AirPlay device ID at %s: %s", path, strerror(errno));
    free(temp);
    return;
  }

  int written = dprintf(fd, "%02x:%02x:%02x:%02x:%02x:%02x\n", id[0], id[1], id[2], id[3], id[4],
                        id[5]);
  int closed = close(fd);
  if (written != 18 || closed != 0) {
    warn("Could not write the AirPlay device ID at %s", path);
  } else if (link(temp, path) != 0) {
    if (errno == EEXIST)
      sps_load_device_id(path, id);
    else
      warn("Could not persist the AirPlay device ID at %s: %s", path, strerror(errno));
  }
  unlink(temp);
  free(temp);
}
