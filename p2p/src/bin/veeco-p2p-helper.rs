use std::{
    env,
    io::{self, BufRead},
    path::PathBuf,
};

fn parse_arg(args: &[String], flag: &str) -> Option<String> {
    args.iter()
        .position(|a| a == flag)
        .and_then(|i| args.get(i + 1))
        .cloned()
}

#[tokio::main(flavor = "multi_thread", worker_threads = 2)]
async fn main() {
    let args: Vec<String> = env::args().skip(1).collect();
    let key_file = parse_arg(&args, "--key-file")
        .map(PathBuf::from)
        .unwrap_or_else(|| PathBuf::from("p2p_node.key"));
    let target = parse_arg(&args, "--target").unwrap_or_else(|| "127.0.0.1:8765".to_string());
    let relay_url = parse_arg(&args, "--relay-url");

    let auth_token = if args.iter().any(|a| a == "--auth-stdin") {
        let stdin = io::stdin();
        let mut line = String::new();
        if stdin.lock().read_line(&mut line).is_err() {
            veeco_p2p::emit_error("failed_to_read_auth_stdin");
            std::process::exit(2);
        }
        line.trim().to_string()
    } else if let Some(tok) = parse_arg(&args, "--auth-token") {
        tok
    } else if let Ok(tok) = env::var("VEECO_P2P_AUTH_TOKEN") {
        tok
    } else {
        veeco_p2p::emit_error("missing_auth_token");
        std::process::exit(2);
    };

    tokio::select! {
        res = veeco_p2p::run_host_server(&key_file, target, auth_token, relay_url) => {
            if let Err(e) = res {
                veeco_p2p::emit_error(&e);
                std::process::exit(1);
            }
        }
        _ = tokio::signal::ctrl_c() => {}
    }
}
