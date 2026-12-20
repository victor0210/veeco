#ifndef VEECO_P2P_H
#define VEECO_P2P_H

#include <stdint.h>

#ifdef __cplusplus
extern "C" {
#endif

// Start or replace the P2P QUIC client tunnel to a paired Mac iroh endpoint.
// Returns local 127.0.0.1 TCP port (>0) on success, or <=0 on error.
int32_t veeco_p2p_start_client(
    const char *node_id_hex,
    const char *relay_url,
    const char *direct_addrs_json,
    const char *auth_token,
    const char *alpn
);

// Returns a newly allocated JSON string describing current P2P state:
// {"active":bool,"connected":bool,"is_direct":bool,"path":"direct"|"relay"|"connecting"|"idle",
//  "remote_addr":"...","rtt_ms":int,"local_port":int,"error":"..."}
// Caller must release the returned pointer with veeco_p2p_free_string().
char *veeco_p2p_status_json(void);

// Stop any running P2P client tunnel and release its local listener/endpoint.
void veeco_p2p_stop_client(void);

// Free a C string returned by veeco_p2p_status_json().
void veeco_p2p_free_string(char *ptr);

#ifdef __cplusplus
}
#endif

#endif
