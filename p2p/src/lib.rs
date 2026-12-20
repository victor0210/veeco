//! Veeco native iroh QUIC P2P tunnel.
//!
//! - Mac sidecar (`veeco-p2p-helper`) runs `run_host_server` exposing an E2EE
//!   QUIC endpoint (`veeco/p2p/1`) that validates a per-boot random auth token
//!   preamble on each bi-stream before splicing traffic to `127.0.0.1:<port>`.
//! - iOS app links `libveeco_p2p.a` and calls the C FFI (`veeco_p2p_*`) to run
//!   an in-process loopback TCP->QUIC proxy (`127.0.0.1:<local_port>`) with
//!   automatic UDP NAT hole-punching and direct-path telemetry.

use std::{
    ffi::{CStr, CString},
    fs,
    net::{IpAddr, SocketAddr},
    os::raw::c_char,
    path::Path,
    str::FromStr,
    sync::{Arc, Mutex, OnceLock},
    time::Duration,
};

use iroh::{
    endpoint::{presets, Connection, IdleTimeout, QuicTransportConfig, VarInt},
    Endpoint, EndpointAddr, PublicKey, RelayConfig, RelayMap, RelayMode, RelayUrl, SecretKey,
    TransportAddr, Watcher,
};
use serde::Serialize;
use tokio::{
    io::{AsyncBufReadExt, BufReader},
    net::{TcpListener, TcpStream},
    runtime::Runtime,
    sync::watch,
};

pub const DEFAULT_ALPN: &[u8] = b"veeco/p2p/1";
pub const DEFAULT_ALPN_STR: &str = "veeco/p2p/1";
const AUTH_LINE_MAX: usize = 128;

#[derive(Debug, Clone, Serialize, Default)]
pub struct ClientStatus {
    pub active: bool,
    pub connected: bool,
    pub is_direct: bool,
    pub path: String,
    pub remote_addr: String,
    pub rtt_ms: i64,
    pub local_port: i32,
    pub error: String,
}

#[derive(Debug, Clone, Serialize)]
struct AddrEvent<'a> {
    event: &'static str,
    node_id: String,
    relay_url: String,
    direct_addrs: Vec<String>,
    alpn: &'a str,
}

#[derive(Debug, Clone, Serialize)]
struct ErrorEvent {
    event: &'static str,
    message: String,
}

struct ClientState {
    runtime: Runtime,
    status: Arc<Mutex<ClientStatus>>,
    stop_tx: Mutex<Option<watch::Sender<bool>>>,
}

static CLIENT_STATE: OnceLock<ClientState> = OnceLock::new();

fn client_state() -> &'static ClientState {
    CLIENT_STATE.get_or_init(|| {
        let runtime = tokio::runtime::Builder::new_multi_thread()
            .worker_threads(2)
            .thread_name("veeco-p2p")
            .enable_all()
            .build()
            .expect("failed to build veeco-p2p tokio runtime");
        ClientState {
            runtime,
            status: Arc::new(Mutex::new(ClientStatus {
                path: "idle".to_string(),
                ..Default::default()
            })),
            stop_tx: Mutex::new(None),
        }
    })
}

fn constant_time_eq(a: &[u8], b: &[u8]) -> bool {
    if a.len() != b.len() {
        return false;
    }
    let mut diff: u8 = 0;
    for (x, y) in a.iter().zip(b.iter()) {
        diff |= x ^ y;
    }
    diff == 0
}

fn build_quic_transport_config() -> QuicTransportConfig {
    let mut cfg = QuicTransportConfig::builder();
    if let Ok(idle) = IdleTimeout::try_from(Duration::from_secs(30)) {
        cfg = cfg.max_idle_timeout(Some(idle));
    }
    // Tight per-stream receive window (128 KB) so H.264 streams get crisp QUIC backpressure
    // instead of silently buffering seconds of stale P-frames inside transport queues.
    cfg.keep_alive_interval(Duration::from_secs(5))
        .stream_receive_window(VarInt::from_u32(128 * 1024))
        .send_window(512 * 1024)
        .build()
}

fn is_usable_direct_ip(ip: IpAddr) -> bool {
    if ip.is_unspecified() || ip.is_loopback() || ip.is_multicast() {
        return false;
    }
    match ip {
        IpAddr::V4(v4) => {
            let o = v4.octets();
            // Reject Clash/Mihomo TUN fake-IP range (198.18.0.0/15) and IPv4 link-local (169.254.0.0/16).
            if (o[0] == 198 && (o[1] == 18 || o[1] == 19)) || (o[0] == 169 && o[1] == 254) {
                return false;
            }
            true
        }
        IpAddr::V6(v6) => {
            let s0 = v6.segments()[0];
            // Reject IPv6 link-local (fe80::/10).
            (s0 & 0xffc0) != 0xfe80
        }
    }
}

fn is_public_iroh_relay(url: &RelayUrl) -> bool {
    let host = url.host_str().unwrap_or("").to_ascii_lowercase();
    let trimmed = host.trim_end_matches('.');
    trimmed.ends_with(".iroh.link") || trimmed.ends_with(".iroh.network")
}

fn build_relay_mode(relay_url: Option<&str>) -> RelayMode {
    if let Some(raw) = relay_url {
        let trimmed = raw.trim();
        if !trimmed.is_empty() {
            if let Ok(url) = RelayUrl::from_str(trimmed) {
                let map = RelayMap::from_iter([RelayConfig::from(url)]);
                return RelayMode::Custom(map);
            }
        }
    }
    RelayMode::Default
}

fn build_client_relay_mode(relay_url: Option<&str>) -> RelayMode {
    if let Some(raw) = relay_url {
        let trimmed = raw.trim();
        if !trimmed.is_empty() {
            if let Ok(url) = RelayUrl::from_str(trimmed) {
                // Only pin Custom relay for self-hosted relays; for public n0 relays let
                // iPhone pick its own fastest home relay (e.g. aps1-1) while dialing Mac's
                // advertised EndpointAddr (which already carries Mac's relay + direct IPs).
                if !is_public_iroh_relay(&url) {
                    let map = RelayMap::from_iter([RelayConfig::from(url)]);
                    return RelayMode::Custom(map);
                }
            }
        }
    }
    RelayMode::Default
}

pub fn load_or_create_secret_key(key_path: &Path) -> Result<SecretKey, String> {
    if key_path.is_file() {
        let content = fs::read_to_string(key_path).map_err(|e| format!("read key: {e}"))?;
        let trimmed = content.trim();
        let bytes = hex::decode(trimmed).map_err(|e| format!("decode key hex: {e}"))?;
        if bytes.len() == 32 {
            let mut arr = [0u8; 32];
            arr.copy_from_slice(&bytes);
            return Ok(SecretKey::from_bytes(&arr));
        }
    }
    let key = SecretKey::from_bytes(&entropy_32());
    if let Some(parent) = key_path.parent() {
        let _ = fs::create_dir_all(parent);
    }
    let encoded = hex::encode(key.to_bytes());
    fs::write(key_path, encoded).map_err(|e| format!("write key: {e}"))?;
    #[cfg(unix)]
    {
        use std::os::unix::fs::PermissionsExt;
        let _ = fs::set_permissions(key_path, fs::Permissions::from_mode(0o600));
    }
    Ok(key)
}

fn entropy_32() -> [u8; 32] {
    let mut buf = [0u8; 32];
    #[cfg(unix)]
    {
        use std::io::Read;
        if let Ok(mut f) = fs::File::open("/dev/urandom") {
            let _ = f.read_exact(&mut buf);
            return buf;
        }
    }
    let now = std::time::SystemTime::now()
        .duration_since(std::time::UNIX_EPOCH)
        .unwrap_or_default()
        .as_nanos();
    for (i, b) in buf.iter_mut().enumerate() {
        *b = ((now >> ((i % 16) * 8)) ^ (i as u128 * 37)) as u8;
    }
    buf
}

fn extract_addr_parts(addr: &EndpointAddr) -> (String, Vec<String>) {
    let mut relay_url = String::new();
    let mut direct_addrs = Vec::new();
    for ta in addr.addrs.iter() {
        match ta {
            TransportAddr::Relay(url) => {
                if relay_url.is_empty() {
                    relay_url = url.to_string();
                }
            }
            TransportAddr::Ip(sa) => {
                if is_usable_direct_ip(sa.ip()) {
                    direct_addrs.push(sa.to_string());
                }
            }
            _ => {}
        }
    }
    (relay_url, direct_addrs)
}

fn inspect_connection_path(conn: &Connection) -> (bool, String, i64) {
    let mut is_direct = false;
    let mut remote_addr = String::new();
    let mut rtt_ms: i64 = 0;

    let paths = conn.paths();
    for p in paths.iter() {
        if !p.is_selected() {
            continue;
        }
        rtt_ms = p.rtt().as_millis() as i64;
        if p.is_ip() {
            is_direct = true;
            remote_addr = format!("{:?}", p.remote_addr());
        } else if p.is_relay() {
            remote_addr = format!("{:?}", p.remote_addr());
        }
        break;
    }
    (is_direct, remote_addr, rtt_ms)
}

fn emit_json_line<T: Serialize>(value: &T) {
    if let Ok(line) = serde_json::to_string(value) {
        use std::io::Write;
        let stdout = std::io::stdout();
        let mut handle = stdout.lock();
        let _ = writeln!(handle, "{line}");
        let _ = handle.flush();
    }
}

pub async fn run_host_server(
    key_path: &Path,
    target_addr: String,
    auth_token: String,
    relay_url: Option<String>,
) -> Result<(), String> {
    if auth_token.trim().is_empty() {
        return Err("empty auth token".to_string());
    }
    let key = load_or_create_secret_key(key_path)?;
    let relay_mode = build_relay_mode(relay_url.as_deref());
    let transport_cfg = build_quic_transport_config();

    let endpoint = Endpoint::builder(presets::N0)
        .secret_key(key)
        .relay_mode(relay_mode)
        .transport_config(transport_cfg)
        .alpns(vec![DEFAULT_ALPN.to_vec()])
        .bind()
        .await
        .map_err(|e| format!("bind endpoint: {e}"))?;

    let node_id = endpoint.id().to_string();
    let addr_watcher_ep = endpoint.clone();
    let node_id_clone = node_id.clone();
    tokio::spawn(async move {
        let mut watcher = addr_watcher_ep.watch_addr();
        let emit_current = |ea: &EndpointAddr| {
            let (relay, directs) = extract_addr_parts(ea);
            emit_json_line(&AddrEvent {
                event: "addr",
                node_id: node_id_clone.clone(),
                relay_url: relay,
                direct_addrs: directs,
                alpn: DEFAULT_ALPN_STR,
            });
        };
        emit_current(&watcher.get());
        while watcher.updated().await.is_ok() {
            emit_current(&watcher.get());
        }
    });

    let expected_token = Arc::new(auth_token.trim().as_bytes().to_vec());
    let target = Arc::new(target_addr);

    while let Some(incoming) = endpoint.accept().await {
        let expected = Arc::clone(&expected_token);
        let tgt = Arc::clone(&target);
        tokio::spawn(async move {
            let accepting = match incoming.accept() {
                Ok(a) => a,
                Err(_) => return,
            };
            let conn = match accepting.await {
                Ok(c) => c,
                Err(_) => return,
            };
            loop {
                let (mut send, recv) = match conn.accept_bi().await {
                    Ok(s) => s,
                    Err(_) => break,
                };
                let expected_inner = Arc::clone(&expected);
                let tgt_inner = Arc::clone(&tgt);
                tokio::spawn(async move {
                    let mut reader = BufReader::with_capacity(8192, recv);
                    let mut line = Vec::with_capacity(AUTH_LINE_MAX);
                    let read_res = tokio::time::timeout(
                        Duration::from_secs(3),
                        reader.read_until(b'\n', &mut line),
                    )
                    .await;
                    let Ok(Ok(n)) = read_res else {
                        let _ = send.reset(VarInt::from_u32(1));
                        return;
                    };
                    if n == 0 || n > AUTH_LINE_MAX {
                        let _ = send.reset(VarInt::from_u32(2));
                        return;
                    }
                    while matches!(line.last(), Some(b'\n' | b'\r')) {
                        line.pop();
                    }
                    if !constant_time_eq(&line, &expected_inner) {
                        let _ = send.reset(VarInt::from_u32(3));
                        return;
                    }
                    let mut tcp = match TcpStream::connect(tgt_inner.as_str()).await {
                        Ok(t) => t,
                        Err(_) => {
                            let _ = send.reset(VarInt::from_u32(4));
                            return;
                        }
                    };
                    let _ = tcp.set_nodelay(true);
                    let mut quic_bi = tokio::io::join(reader, send);
                    let _ = tokio::io::copy_bidirectional(&mut tcp, &mut quic_bi).await;
                });
            }
        });
    }

    Ok(())
}

fn parse_endpoint_addr(
    node_id_hex: &str,
    relay_url: Option<&str>,
    direct_addrs_json: Option<&str>,
) -> Result<EndpointAddr, String> {
    let pub_key = PublicKey::from_str(node_id_hex.trim())
        .map_err(|e| format!("invalid node_id: {e}"))?;
    let mut addr = EndpointAddr::new(pub_key);
    if let Some(r) = relay_url {
        let tr = r.trim();
        if !tr.is_empty() {
            if let Ok(u) = RelayUrl::from_str(tr) {
                addr = addr.with_relay_url(u);
            }
        }
    }
    if let Some(raw_json) = direct_addrs_json {
        let tr = raw_json.trim();
        if !tr.is_empty() {
            if let Ok(list) = serde_json::from_str::<Vec<String>>(tr) {
                for item in list {
                    if let Ok(sa) = SocketAddr::from_str(item.trim()) {
                        if is_usable_direct_ip(sa.ip()) {
                            addr = addr.with_ip_addr(sa);
                        }
                    }
                }
            }
        }
    }
    Ok(addr)
}

fn update_status<F: FnOnce(&mut ClientStatus)>(f: F) {
    if let Ok(mut s) = client_state().status.lock() {
        f(&mut s);
    }
}

async fn run_client_supervisor(
    listener: TcpListener,
    local_port: i32,
    remote_addr: EndpointAddr,
    relay_url: Option<String>,
    auth_token: String,
    alpn: Vec<u8>,
    mut stop_rx: watch::Receiver<bool>,
) {
    let relay_mode = build_client_relay_mode(relay_url.as_deref());
    let transport_cfg = build_quic_transport_config();
    let endpoint = match Endpoint::builder(presets::N0)
        .relay_mode(relay_mode)
        .transport_config(transport_cfg)
        .bind()
        .await
    {
        Ok(ep) => ep,
        Err(e) => {
            update_status(|s| {
                s.active = false;
                s.connected = false;
                s.is_direct = false;
                s.path = "error".to_string();
                s.error = format!("bind failed: {e}");
            });
            return;
        }
    };

    let active_conn: Arc<tokio::sync::RwLock<Option<Connection>>> =
        Arc::new(tokio::sync::RwLock::new(None));
    let conn_notify = Arc::new(tokio::sync::Notify::new());

    // Background connection & path telemetry supervisor
    let ep_sup = endpoint.clone();
    let conn_sup = Arc::clone(&active_conn);
    let notify_sup = Arc::clone(&conn_notify);
    let mut stop_sup = stop_rx.clone();
    let remote_sup = remote_addr.clone();
    let alpn_sup = alpn.clone();
    let sup_handle = tokio::spawn(async move {
        let mut backoff = Duration::from_millis(400);
        loop {
            if *stop_sup.borrow() {
                break;
            }
            update_status(|s| {
                s.active = true;
                s.connected = false;
                s.is_direct = false;
                s.path = "connecting".to_string();
                s.local_port = local_port;
            });
            let connect_res = tokio::select! {
                _ = stop_sup.changed() => break,
                r = ep_sup.connect(remote_sup.clone(), &alpn_sup) => r,
            };
            match connect_res {
                Ok(conn) => {
                    backoff = Duration::from_millis(400);
                    {
                        let mut guard = conn_sup.write().await;
                        *guard = Some(conn.clone());
                    }
                    notify_sup.notify_waiters();
                    loop {
                        let (is_direct, raddr, rtt_ms) = inspect_connection_path(&conn);
                        update_status(|s| {
                            s.active = true;
                            s.connected = true;
                            s.is_direct = is_direct;
                            s.path = if is_direct { "direct" } else { "relay" }.to_string();
                            s.remote_addr = raddr;
                            s.rtt_ms = rtt_ms;
                            s.local_port = local_port;
                            s.error.clear();
                        });
                        tokio::select! {
                            _ = stop_sup.changed() => {
                                conn.close(VarInt::from_u32(0), b"client_stop");
                                return;
                            }
                            _ = conn.closed() => {
                                break;
                            }
                            _ = tokio::time::sleep(Duration::from_millis(400)) => {}
                        }
                    }
                    {
                        let mut guard = conn_sup.write().await;
                        if guard.as_ref().map(|c| c.stable_id()) == Some(conn.stable_id()) {
                            *guard = None;
                        }
                    }
                }
                Err(e) => {
                    update_status(|s| {
                        s.connected = false;
                        s.is_direct = false;
                        s.path = "connecting".to_string();
                        s.error = format!("{e}");
                    });
                    tokio::select! {
                        _ = stop_sup.changed() => break,
                        _ = tokio::time::sleep(backoff) => {}
                    }
                    backoff = (backoff * 2).min(Duration::from_secs(5));
                }
            }
        }
    });

    // Local 127.0.0.1 TCP -> QUIC bi-stream accept loop
    let auth_bytes = Arc::new(format!("{}\n", auth_token.trim()).into_bytes());
    loop {
        let accepted = tokio::select! {
            _ = stop_rx.changed() => break,
            r = listener.accept() => r,
        };
        let Ok((mut tcp, _)) = accepted else {
            continue;
        };
        let _ = tcp.set_nodelay(true);
        let conn_holder = Arc::clone(&active_conn);
        let notify = Arc::clone(&conn_notify);
        let auth_hdr = Arc::clone(&auth_bytes);
        let mut stop_conn = stop_rx.clone();
        tokio::spawn(async move {
            let conn = loop {
                if let Some(c) = conn_holder.read().await.clone() {
                    break c;
                }
                tokio::select! {
                    _ = stop_conn.changed() => return,
                    _ = tokio::time::timeout(Duration::from_secs(8), notify.notified()) => {
                        if let Some(c) = conn_holder.read().await.clone() {
                            break c;
                        }
                        return;
                    }
                }
            };
            let Ok((mut send, recv)) = conn.open_bi().await else {
                return;
            };
            if send.write_all(&auth_hdr).await.is_err() {
                return;
            }
            let mut quic_bi = tokio::io::join(recv, send);
            let _ = tokio::io::copy_bidirectional(&mut tcp, &mut quic_bi).await;
        });
    }

    sup_handle.abort();
    endpoint.close().await;
    update_status(|s| {
        s.active = false;
        s.connected = false;
        s.is_direct = false;
        s.path = "idle".to_string();
        s.local_port = 0;
        s.rtt_ms = 0;
        s.remote_addr.clear();
    });
}

fn cstr_to_string(ptr: *const c_char) -> Option<String> {
    if ptr.is_null() {
        return None;
    }
    unsafe { CStr::from_ptr(ptr).to_str().ok().map(|s| s.to_string()) }
}

pub fn stop_client_internal() {
    let state = client_state();
    if let Ok(mut guard) = state.stop_tx.lock() {
        if let Some(tx) = guard.take() {
            let _ = tx.send(true);
        }
    }
    update_status(|s| {
        s.active = false;
        s.connected = false;
        s.is_direct = false;
        s.path = "idle".to_string();
        s.local_port = 0;
        s.rtt_ms = 0;
        s.remote_addr.clear();
        s.error.clear();
    });
}

pub fn start_client_internal(
    node_id_hex: &str,
    relay_url: Option<&str>,
    direct_addrs_json: Option<&str>,
    auth_token: &str,
    alpn: Option<&str>,
) -> Result<i32, String> {
    stop_client_internal();
    let remote_addr = parse_endpoint_addr(node_id_hex, relay_url, direct_addrs_json)?;
    let alpn_bytes = alpn
        .map(|s| s.trim())
        .filter(|s| !s.is_empty())
        .unwrap_or(DEFAULT_ALPN_STR)
        .as_bytes()
        .to_vec();
    let state = client_state();
    let listener = state
        .runtime
        .block_on(TcpListener::bind("127.0.0.1:0"))
        .map_err(|e| format!("local bind failed: {e}"))?;
    let local_port = listener
        .local_addr()
        .map_err(|e| format!("local addr failed: {e}"))?
        .port() as i32;

    let (stop_tx, stop_rx) = watch::channel(false);
    if let Ok(mut guard) = state.stop_tx.lock() {
        *guard = Some(stop_tx);
    }
    update_status(|s| {
        s.active = true;
        s.connected = false;
        s.is_direct = false;
        s.path = "connecting".to_string();
        s.local_port = local_port;
        s.error.clear();
    });

    let relay_owned = relay_url.map(|s| s.trim().to_string()).filter(|s| !s.is_empty());
    let token_owned = auth_token.trim().to_string();
    state.runtime.spawn(run_client_supervisor(
        listener,
        local_port,
        remote_addr,
        relay_owned,
        token_owned,
        alpn_bytes,
        stop_rx,
    ));
    Ok(local_port)
}

#[no_mangle]
pub extern "C" fn veeco_p2p_start_client(
    node_id_hex: *const c_char,
    relay_url: *const c_char,
    direct_addrs_json: *const c_char,
    auth_token: *const c_char,
    alpn: *const c_char,
) -> i32 {
    let Some(nid) = cstr_to_string(node_id_hex) else {
        update_status(|s| s.error = "missing node_id".to_string());
        return -1;
    };
    let Some(tok) = cstr_to_string(auth_token) else {
        update_status(|s| s.error = "missing auth_token".to_string());
        return -2;
    };
    let relay = cstr_to_string(relay_url);
    let directs = cstr_to_string(direct_addrs_json);
    let alpn_s = cstr_to_string(alpn);
    match start_client_internal(
        &nid,
        relay.as_deref(),
        directs.as_deref(),
        &tok,
        alpn_s.as_deref(),
    ) {
        Ok(port) => port,
        Err(e) => {
            update_status(|s| {
                s.active = false;
                s.path = "error".to_string();
                s.error = e;
            });
            -3
        }
    }
}

#[no_mangle]
pub extern "C" fn veeco_p2p_status_json() -> *mut c_char {
    let snap = client_state()
        .status
        .lock()
        .map(|s| s.clone())
        .unwrap_or_default();
    let json = serde_json::to_string(&snap).unwrap_or_else(|_| "{}".to_string());
    CString::new(json).unwrap_or_default().into_raw()
}

#[no_mangle]
pub extern "C" fn veeco_p2p_stop_client() {
    stop_client_internal();
}

#[no_mangle]
pub extern "C" fn veeco_p2p_free_string(ptr: *mut c_char) {
    if !ptr.is_null() {
        unsafe {
            let _ = CString::from_raw(ptr);
        }
    }
}

pub fn emit_error(msg: &str) {
    emit_json_line(&ErrorEvent {
        event: "error",
        message: msg.to_string(),
    });
}
