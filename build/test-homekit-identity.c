#include <assert.h>
#include <gcrypt.h>
#include <sodium.h>
#include <stdio.h>
#include <string.h>

#include "pair_ap/pair.h"
#include "pair_ap/pair-internal.h"

int main(void) {
  const char *device_id = "02:12:34:56:78:ab";
  const char *pi = "db8bad2e-16ff-54cf-95a1-5617e1c64ce0";
  uint8_t advertised_pk[32];

  assert(gcry_check_version(NULL) != NULL);
  gcry_control(GCRYCTL_DISABLE_SECMEM, 0);
  gcry_control(GCRYCTL_INITIALIZATION_FINISHED, 0);
  assert(sodium_init() >= 0);

  pair_public_key_get(PAIR_SERVER_HOMEKIT, advertised_pk, device_id);
  struct pair_setup_context *setup = pair_setup_new(PAIR_SERVER_HOMEKIT, NULL, NULL, NULL, device_id);
  struct pair_verify_context *verify = pair_verify_new(PAIR_SERVER_HOMEKIT, NULL, NULL, NULL, device_id);
  assert(setup && verify);
  assert(strcmp(setup->sctx.server.device_id, device_id) == 0);
  assert(strcmp(verify->vctx.server.device_id, device_id) == 0);

  assert(pair_setup_set_server_identifier(setup, pi) == 0);
  assert(pair_verify_set_server_identifier(verify, pi) == 0);
  assert(strcmp(setup->sctx.server.device_id, pi) == 0);
  assert(strcmp(verify->vctx.server.device_id, pi) == 0);
  assert(memcmp(setup->sctx.server.public_key, advertised_pk, sizeof(advertised_pk)) == 0);
  assert(memcmp(verify->vctx.server.server_public_key, advertised_pk, sizeof(advertised_pk)) == 0);

  pair_setup_free(setup);
  pair_verify_free(verify);
  puts("HomeKit pair-setup and pair-verify use pi and keep the advertised signing key");
  return 0;
}
