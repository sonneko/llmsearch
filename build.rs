use std::process::Command;

fn main() {
    println!("cargo:rerun-if-env-changed=RUSTC_VERSION");
    println!("cargo:rerun-if-env-changed=RUSTC");

    // 先頭の `rustc ` を取り除き、`RUSTC_VERSION` は版文字列のみを保持する
    // （`doctor` の版数行が `rustc rustc ...` と二重表示するのを防ぐ）。
    let version = std::env::var("RUSTC_VERSION")
        .ok()
        .filter(|value| !value.trim().is_empty())
        .or_else(|| {
            let rustc = std::env::var_os("RUSTC").unwrap_or_else(|| "rustc".into());
            let output = Command::new(rustc).arg("--version").output().ok()?;
            if !output.status.success() {
                return None;
            }
            Some(String::from_utf8_lossy(&output.stdout).trim().to_string())
        })
        .unwrap_or_else(|| "version unavailable at build time".to_string())
        .trim_start_matches("rustc ")
        .trim()
        .to_string();

    println!("cargo:rustc-env=RUSTC_VERSION={version}");
}
