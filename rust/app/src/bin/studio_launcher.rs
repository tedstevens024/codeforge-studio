//! CodeForge Studio launcher - the exe end users double-click in the distributable.
//!
//! What it does, in order:
//!   1. finds the install folder (next to this exe): the Rust front door
//!      (`CodeForgeStudio-Server.exe`) and the bundled Python backend (`server/CodeForgeServer.exe`);
//!   2. picks a free loopback port (CODEFORGE_PORT or 8787, scanning upward);
//!   3. points the app at install-local data folders (output/, levels/, ai_settings.json) so
//!      nothing is written into Program Files or the bundle;
//!   4. starts the front door (which starts the backend and serves the 70 native Rust routes
//!      + proxies the rest), waits until the studio answers /api/health, opens the browser;
//!   5. waits for the studio to exit and passes its exit code through.
//!
//! Std-only on purpose: no server dependencies, tiny binary, instant start.

use std::env;
use std::fs;
use std::io::{BufRead, BufReader, Write};
use std::net::{SocketAddr, TcpListener, TcpStream};
use std::path::PathBuf;
use std::process::{Command, Stdio};
use std::time::Duration;

const READY_TIMEOUT: Duration = Duration::from_secs(180); // PyInstaller cold start + uvicorn imports

fn main() {
    let exe_dir = env::current_exe()
        .expect("launcher location")
        .parent()
        .expect("launcher folder")
        .to_path_buf();

    println!("============================================================");
    println!("  CodeForge Studio");
    println!("  Install folder: {}", exe_dir.display());
    println!("============================================================");

    let front_door = first_existing(
        &exe_dir,
        &[r"CodeForgeStudio-Server.exe", r"run_original.exe"],
    );
    let front_door = match front_door {
        Some(p) => p,
        None => fail(
            &exe_dir,
            "CodeForgeStudio-Server.exe (the Rust studio server) is missing from this folder.\n\
             Re-download or re-extract the full package - do not run the launcher from a partial copy.",
        ),
    };
    let backend = first_existing(&exe_dir, &[r"server\CodeForgeServer.exe"]);
    let backend = match backend {
        Some(p) => p,
        None => fail(
            &exe_dir,
            "server\\CodeForgeServer.exe (the bundled Python backend) is missing from this folder.\n\
             Re-download or re-extract the full package - do not run the launcher from a partial copy.",
        ),
    };

    // A free loopback port for the studio (the front door starts the backend on its own free port).
    let base_port: u16 = env::var("CODEFORGE_PORT")
        .ok()
        .and_then(|v| v.parse().ok())
        .unwrap_or(8787);
    let port = (base_port..base_port.saturating_add(100))
        .find(|p| TcpListener::bind(SocketAddr::from(([127, 0, 0, 1], *p))).is_ok())
        .unwrap_or_else(|| fail(&exe_dir, "no free loopback port found in 8787-8886."));

    // Install-local, writable data folders (the bundle itself stays read-only-friendly).
    for dir in ["output", "levels"] {
        let _ = fs::create_dir_all(exe_dir.join(dir));
    }

    println!("Starting the studio on http://127.0.0.1:{port} ...");
    println!("(this window is the server console - keep it open while you work, close it to stop)");
    println!();

    let child = Command::new(&front_door)
        .env("PORT", port.to_string())
        .env("CODEFORGE_PORT", port.to_string())
        .env("CODEFORGE_BASE_DIR", &exe_dir)
        .env("CODEFORGE_REPO_ROOT", &exe_dir)
        .env("CODEFORGE_BACKEND_EXE", &backend)
        .env("CODEFORGE_OUTPUT_DIR", exe_dir.join("output"))
        .env("CODEFORGE_LEVELS_DIR", exe_dir.join("levels"))
        .env("CODEFORGE_AI_SETTINGS", exe_dir.join("ai_settings.json"))
        .env("PYTHONIOENCODING", "utf-8")
        .current_dir(&exe_dir)
        .stdin(Stdio::inherit())
        .stdout(Stdio::inherit())
        .stderr(Stdio::inherit())
        .spawn();
    let mut child = match child {
        Ok(c) => c,
        Err(e) => fail(&exe_dir, &format!("could not start {front_door:?}: {e}")),
    };

    // Wait until the studio really answers, then open the browser.
    let deadline = std::time::Instant::now() + READY_TIMEOUT;
    let mut opened = false;
    while std::time::Instant::now() < deadline {
        if match child.try_wait() {
            Ok(Some(status)) => {
                eprintln!();
                eprintln!("[CodeForge] The studio server exited early with {status}. See the messages above.");
                pause();
                std::process::exit(status.code().unwrap_or(1));
            }
            _ => http_ok(port, "/api/health"),
        } {
            if !opened {
                opened = true;
                println!();
                println!("Studio is up - opening http://127.0.0.1:{port}/ in your browser.");
                let _ = Command::new("cmd")
                    .args(["/C", "start", "", &format!("http://127.0.0.1:{port}/")])
                    .spawn();
                println!("Close this window (or press Ctrl+C) to stop the studio.");
            }
            break;
        }
        std::thread::sleep(Duration::from_millis(400));
    }
    if !opened {
        println!();
        println!(
            "[CodeForge] The studio did not answer within {} s - it may still be starting;",
            READY_TIMEOUT.as_secs()
        );
        println!("open http://127.0.0.1:{port}/ manually, or check the messages above.");
    }

    let status = child.wait();
    match status {
        Ok(s) => std::process::exit(s.code().unwrap_or(0)),
        Err(e) => {
            eprintln!("[CodeForge] lost track of the studio server: {e}");
            std::process::exit(1);
        }
    }
}

fn first_existing(dir: &std::path::Path, candidates: &[&str]) -> Option<PathBuf> {
    candidates
        .iter()
        .map(|rel| dir.join(rel))
        .find(|p| p.is_file())
}

/// Minimal HTTP/1.1 GET over a raw socket - enough for the health probe, no deps.
fn http_ok(port: u16, path: &str) -> bool {
    let Ok(stream) = TcpStream::connect(SocketAddr::from(([127, 0, 0, 1], port))) else {
        return false;
    };
    let Ok(mut stream) = stream.try_clone().map(|s| {
        let _ = s.set_read_timeout(Some(Duration::from_secs(3)));
        let _ = s.set_write_timeout(Some(Duration::from_secs(3)));
        s
    }) else {
        return false;
    };
    let request = format!(
        "GET {path} HTTP/1.1\r\nHost: 127.0.0.1:{port}\r\nConnection: close\r\n\r\n"
    );
    if stream.write_all(request.as_bytes()).is_err() {
        return false;
    }
    let mut reader = BufReader::new(stream);
    let mut line = String::new();
    match reader.read_line(&mut line) {
        Ok(n) if n > 0 => line.starts_with("HTTP/") && line.contains(" 200"),
        _ => false,
    }
}

fn fail(_exe_dir: &PathBuf, message: &str) -> ! {
    eprintln!();
    eprintln!("[CodeForge] {message}");
    pause();
    std::process::exit(1);
}

/// Keep the console open so double-click users can read the error.
fn pause() {
    let mut buf = String::new();
    let _ = std::io::stdin().read_line(&mut buf);
}