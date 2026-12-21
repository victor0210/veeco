use std::{
    fs,
    time::{Duration, SystemTime, UNIX_EPOCH},
};

use tokio::{
    io::{AsyncReadExt, AsyncWriteExt},
    net::{TcpListener, TcpStream},
};

#[test]
fn e2e_quic_loopback_auth_and_forwarding() {
    let rt = tokio::runtime::Builder::new_multi_thread()
        .worker_threads(2)
        .enable_all()
        .build()
        .expect("tokio rt");

    // 1. Mock local HTTP server on 127.0.0.1:0
    let (mock_port, mock_handle) = rt.block_on(async {
        let listener = TcpListener::bind("127.0.0.1:0").await.expect("mock bind");
        let port = listener.local_addr().unwrap().port();
        let h = tokio::spawn(async move {
            loop {
                let Ok((mut s, _)) = listener.accept().await else {
                    break;
                };
                tokio::spawn(async move {
                    let mut buf = [0u8; 1024];
                    let _ = s.read(&mut buf).await;
                    let body = r#"{"ok":true,"p2p":"e2e"}"#;
                    let resp = format!(
                        "HTTP/1.1 200 OK\r\nContent-Type: application/json\r\nContent-Length: {}\r\nConnection: close\r\n\r\n{}",
                        body.len(),
                        body
                    );
                    let _ = s.write_all(resp.as_bytes()).await;
                    let _ = s.shutdown().await;
                });
            }
        });
        (port, h)
    });

    // 2. Spawn veeco-p2p-helper pointing to the mock HTTP server
    let stamp = SystemTime::now()
        .duration_since(UNIX_EPOCH)
        .unwrap()
        .as_nanos();
    let key_path = std::env::temp_dir().join(format!("veeco_p2p_test_{stamp}.key"));
    let auth_tok = "0123456789abcdef0123456789abcdef";

    let host_key_path = key_path.clone();
    let target_addr = format!("127.0.0.1:{mock_port}");
    let host_handle = rt.spawn(async move {
        let _ = veeco_p2p::run_host_server(&host_key_path, target_addr, auth_tok.to_string(), None).await;
    });

    // Wait for key file to be created and compute public node_id
    let mut node_id_hex = String::new();
    for _ in 0..30 {
        if key_path.is_file() {
            let key = veeco_p2p::load_or_create_secret_key(&key_path).expect("load key");
            node_id_hex = key.public().to_string();
            break;
        }
        std::thread::sleep(Duration::from_millis(100));
    }
    assert!(!node_id_hex.is_empty(), "host key was not created");
    std::thread::sleep(Duration::from_millis(400));

    // 3. Connect with WRONG auth token -> MUST fail to receive HTTP 200
    let bad_port = veeco_p2p::start_client_internal(
        &node_id_hex,
        None,
        None,
        "ffffffffffffffffffffffffffffffff",
        Some(veeco_p2p::DEFAULT_ALPN_STR),
    )
    .expect("start bad client");
    assert!(bad_port > 0);
    std::thread::sleep(Duration::from_millis(900));
    let bad_resp = rt.block_on(async {
        let mut s = TcpStream::connect(format!("127.0.0.1:{bad_port}")).await.ok()?;
        let _ = s.write_all(b"GET /health HTTP/1.1\r\nHost: localhost\r\nConnection: close\r\n\r\n").await;
        let mut out = String::new();
        let _ = tokio::time::timeout(Duration::from_secs(2), s.read_to_string(&mut out)).await;
        Some(out)
    });
    assert!(
        !bad_resp.unwrap_or_default().contains("200 OK"),
        "wrong auth_token must NOT reach target server"
    );
    veeco_p2p::stop_client_internal();

    // 4. Connect with VALID auth token -> MUST forward GET /health and receive HTTP 200 JSON
    let good_port = veeco_p2p::start_client_internal(
        &node_id_hex,
        None,
        None,
        auth_tok,
        Some(veeco_p2p::DEFAULT_ALPN_STR),
    )
    .expect("start good client");
    assert!(good_port > 0);

    let mut got_ok = false;
    for _ in 0..25 {
        let out = rt.block_on(async {
            let mut s = TcpStream::connect(format!("127.0.0.1:{good_port}")).await.ok()?;
            let _ = s.write_all(b"GET /health HTTP/1.1\r\nHost: localhost\r\nConnection: close\r\n\r\n").await;
            let mut buf = String::new();
            let _ = tokio::time::timeout(Duration::from_secs(3), s.read_to_string(&mut buf)).await;
            Some(buf)
        });
        if out.unwrap_or_default().contains(r#""p2p":"e2e""#) {
            got_ok = true;
            break;
        }
        std::thread::sleep(Duration::from_millis(350));
    }

    veeco_p2p::stop_client_internal();
    host_handle.abort();
    mock_handle.abort();
    let _ = fs::remove_file(&key_path);

    assert!(got_ok, "valid auth_token client must proxy GET /health over iroh QUIC");
}
