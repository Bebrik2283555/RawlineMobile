"""Adapt local CSQTT (2.5.0+ with VK Teams) to RawlineMobile's private CSQTT_CONFIG_FILE and FD IPC."""
from pathlib import Path
import sys

root = Path(sys.argv[1]).resolve()
main = root / "rust-client/main.rs"
s = main.read_text(encoding="utf-8")


def replace_once(before: str, after: str) -> None:
    global s
    n = s.count(before)
    if n != 1:
        raise SystemExit(f"prepare_csqtt_teams_mobile: expected 1 match for {before!r}, got {n}")
    s = s.replace(before, after, 1)


if "fn mobile_config()" not in s:
    replace_once(
        "std::env::args().map(normalize_cli_argument).collect()",
        '''let mut args: Vec<String> = std::env::args().map(normalize_cli_argument).collect();
    if let Some(config) = mobile_config() { args.extend(mobile_arguments(&config)); }
    args''',
    )
    replace_once(
        'let password = std::env::var("CSQTT_PASSWORD").unwrap_or_default();',
        '''let password = mobile_config().and_then(|c| c["password"].as_str().map(str::to_owned))
        .unwrap_or_else(|| std::env::var("CSQTT_PASSWORD").unwrap_or_default());''',
    )
    replace_once(
        "let bootstrap = read_vk_js_bootstrap(&mut stdin).await?;",
        '''let bootstrap = match mobile_config().and_then(|c| c["vk_access_token"].as_str().map(str::to_owned)) {
            Some(token) if !token.is_empty() => vk_js_calls::Bootstrap { token },
            _ => read_vk_js_bootstrap(&mut stdin).await?,
        };''',
    )
    s += r'''

fn mobile_arguments(config: &serde_json::Value) -> Vec<String> {
    let mut args = Vec::new();
    for (key, flag) in [
        ("peer", "peer"),
        ("listen", "listen"),
        ("obfs", "obfs"),
        ("captcha_mode", "captcha-mode"),
        ("fingerprint", "fingerprint"),
        ("client_ids", "client-ids"),
        ("custom_turn_ips", "custom-turn-ips"),
        ("srtp_mode", "srtp-mode"),
        ("turn_transport", "turn-transport"),
        ("salt", "salt"),
        ("teams_cache", "teams-cache"),
    ] {
        if let Some(value) = config[key].as_str() {
            if !value.is_empty() {
                args.push(format!("--{flag}={value}"));
            }
        }
    }
    let vk_auth = config["vk_auth"].as_str().unwrap_or("");
    let hash_source = config["hash_source"].as_str().unwrap_or("");
    if vk_auth.eq_ignore_ascii_case("teams") {
        args.push("--vk-auth-mode=teams".to_owned());
        args.push("--exact-workers".to_owned());
    } else if vk_auth.eq_ignore_ascii_case("account") && hash_source != "auto_js" {
        args.push("--vk-auth-mode=account".to_owned());
    } else if let Some(value) = config["vk_anon_path"].as_str() {
        if !value.is_empty() {
            args.push(format!("--vk-auth-mode={value}"));
        }
    }
    if let Some(hashes) = config["hashes"].as_array() {
        let hashes: Vec<_> = hashes.iter().filter_map(|h| h.as_str()).collect();
        if !hashes.is_empty() {
            args.push(format!("--vk={}", hashes.join(",")));
        }
    }
    for (key, flag) in [("workers", "workers"), ("generation", "gen")] {
        if let Some(value) = config[key].as_u64() {
            args.push(format!("--{flag}={value}"));
        }
    }
    if hash_source == "auto_js" {
        args.push("--vk-hash-mode=auto_js".to_owned());
    }
    args
}

fn mobile_config() -> Option<serde_json::Value> {
    let path = std::env::var("CSQTT_CONFIG_FILE").ok()?;
    let bytes = std::fs::read(path).unwrap_or_else(|_| {
        eprintln!("Cannot read private CSQTT configuration");
        std::process::exit(2)
    });
    Some(serde_json::from_slice(&bytes).unwrap_or_else(|_| {
        eprintln!("Invalid private CSQTT configuration");
        std::process::exit(2)
    }))
}

#[cfg(test)]
mod mobile_arguments_tests {
    use super::*;

    #[test]
    fn mobile_teams_config_with_tun_uds_has_no_duplicate_clap_flags() {
        let config = serde_json::json!({
            "peer": "192.0.2.1:46000",
            "listen": "127.0.0.1:9000",
            "password": "secret",
            "obfs": "unified",
            "captcha_mode": "auto",
            "fingerprint": "firefox",
            "client_ids": "8202606,6287487",
            "srtp_mode": "auto",
            "turn_transport": "udp",
            "salt": "0123456789abcdef",
            "generation": 42,
            "workers": 54,
            "vk_auth": "teams",
            "vk_anon_path": "vkcalls",
            "hash_source": "manual",
            "hashes": [],
            "teams_cache": "/data/user/0/app.rawline.mobile.debug/no_backup/teams_creds_csqtt.json"
        });
        let mut args = vec![
            "libcsqtt_transport.so".to_owned(),
            "--tun-uds".to_owned(),
            "/data/user/0/app.rawline.mobile.debug/cache/csqtt-ipc/fd".to_owned(),
        ];
        args.extend(mobile_arguments(&config));
        let parsed = Arguments::try_parse_from(args).expect("clap should parse mobile teams args cleanly");
        assert_eq!(parsed.vk_auth_mode, "teams");
        assert!(parsed.exact_workers);
        assert_eq!(parsed.workers, 54);
        assert_eq!(parsed.teams_cache, "/data/user/0/app.rawline.mobile.debug/no_backup/teams_creds_csqtt.json");
        assert_eq!(parsed.tun_uds, "/data/user/0/app.rawline.mobile.debug/cache/csqtt-ipc/fd");
        assert!(validate_run_args(&parsed.peer, &parsed.vk, &parsed.vk_auth_mode, &parsed.vk_hash_mode).is_ok());
    }

    #[test]
    fn mobile_account_and_auto_js_configs_parse_cleanly() {
        let account = serde_json::json!({
            "peer": "192.0.2.1:46000",
            "vk_auth": "account",
            "vk_anon_path": "vkcalls",
            "hash_source": "manual",
            "hashes": ["aaaaaaaaaaaaaaaa"],
            "workers": 10
        });
        let parsed = Arguments::try_parse_from(
            std::iter::once("libcsqtt_transport.so".to_owned()).chain(mobile_arguments(&account)),
        )
        .unwrap();
        assert_eq!(parsed.vk_auth_mode, "account");
        assert!(!parsed.exact_workers);

        let auto_js = serde_json::json!({
            "peer": "192.0.2.1:46000",
            "vk_auth": "anonymous",
            "vk_anon_path": "auto_js",
            "hash_source": "auto_js",
            "workers": 100
        });
        let parsed = Arguments::try_parse_from(
            std::iter::once("libcsqtt_transport.so".to_owned()).chain(mobile_arguments(&auto_js)),
        )
        .unwrap();
        assert_eq!(parsed.vk_auth_mode, "auto_js");
        assert_eq!(parsed.vk_hash_mode, "auto_js");
    }
}
'''
    main.write_text(s, encoding="utf-8", newline="\n")
print("prepare_csqtt_teams_mobile.py applied cleanly")
