//! Export check for the Rust port: `export_standalone_game` must work with only a prebuilt binary
//! (no `engine/target/`, no Cargo, no rustup). Kept as its own integration-test binary with a
//! single test so mutating `CODEFORGE_*` environment variables cannot race other tests.

use std::fs;
use std::path::PathBuf;

fn binary_name() -> &'static str {
    if cfg!(windows) {
        "codeforge_engine.exe"
    } else {
        "codeforge_engine"
    }
}

#[test]
fn export_standalone_game_copies_prebuilt_binary_without_cargo() {
    let base = std::env::temp_dir().join(format!("codeforge-ebrs-export-{}", std::process::id()));
    let _ = fs::remove_dir_all(&base);
    let engine = base.join("engine");
    let scenes = engine.join("scenes");
    let scripts = engine.join("scripts");
    fs::create_dir_all(&scenes).unwrap();
    fs::create_dir_all(&scripts).unwrap();
    fs::create_dir_all(engine.join("assets").join("shaders")).unwrap();
    fs::write(scenes.join("wave.json"), r#"{"version":3,"entities":[]}"#).unwrap();
    fs::write(scripts.join("game_rules.lua"), "function on_start() end\n").unwrap();
    fs::write(
        engine.join("assets").join("shaders").join("fx.wgsl"),
        "// shader\n",
    )
    .unwrap();
    // Only a prebuilt binary exists: there is no engine/target directory at all.
    let prebuilt = engine.join(binary_name());
    fs::write(&prebuilt, b"MZ-prebuilt-engine").unwrap();
    let dest: PathBuf = base.join("exported_demo");

    // SAFETY: this is the only test in this process; the variables are restored before returning.
    unsafe {
        std::env::set_var("CODEFORGE_BASE_DIR", &base);
        std::env::remove_var("CODEFORGE_ENGINE_BIN");
        std::env::remove_var("CODEFORGE_OUTPUT_DIR");
        std::env::remove_var("CODEFORGE_WORKSPACES_DIR");
    }

    let res = engine_bridge_rs::port::export_standalone_game(
        "wave.json".to_string(),
        "demo".to_string(),
        Some(dest.to_string_lossy().to_string()),
    );
    let res = match res {
        Ok(v) => v,
        Err(e) => panic!("export failed with a prebuilt binary present: {e}"),
    };
    assert_eq!(res["ok"], true, "{res}");
    assert_eq!(
        fs::read(dest.join(binary_name())).unwrap(),
        b"MZ-prebuilt-engine",
        "the prebuilt binary must be copied byte-for-byte under its canonical name"
    );
    assert!(dest.join("scenes").join("wave.json").is_file());
    assert!(dest.join("scripts").join("game_rules.lua").is_file());
    assert!(dest.join("assets").join("shaders").join("fx.wgsl").is_file());
    let bat = fs::read_to_string(dest.join("PLAY_GAME.bat")).unwrap();
    assert!(bat.contains(binary_name()), "{bat}");
    assert!(bat.contains("--scene \"scenes\\wave.json\""), "{bat}");

    // Missing binary: actionable error instead of the old dead-end message.
    fs::remove_file(&prebuilt).unwrap();
    let err = engine_bridge_rs::port::export_standalone_game(
        "wave.json".to_string(),
        "demo".to_string(),
        Some(dest.to_string_lossy().to_string()),
    )
    .expect_err("export must fail when no engine binary exists");
    assert!(
        err.starts_with("FileNotFoundError: Native engine binary not found"),
        "{err}"
    );
    assert!(err.contains("GitHub Releases"), "{err}");
    assert!(err.contains("CODEFORGE_ENGINE_BIN"), "{err}");

    let _ = fs::remove_dir_all(&base);
}
