mod lua_runtime;
mod controller;
mod nav;
mod scene;
mod shader;
mod world;

use bevy::core_pipeline::tonemapping::Tonemapping;
use bevy::input::mouse::{AccumulatedMouseMotion, AccumulatedMouseScroll, MouseScrollUnit};
use bevy::mesh::{Indices, PrimitiveTopology};
use bevy::prelude::*;
use bevy::window::PrimaryWindow;
use bevy_rapier3d::prelude::*;
use lua_runtime::{LightOpts, LuaCommand, LuaRuntime, SpawnOpts};
use scene::{load_scene_manifest, SceneEntity, SceneManifest, TerrainData};
use shader::{validate_wgsl_source, CodeForgeMaterial};
use std::collections::{HashMap, HashSet};
use std::path::{Path, PathBuf};
use world::*;

#[derive(Resource)]
struct LoadedScene {
    manifest: SceneManifest,
}

struct LuaEngineResource {
    runtimes: Vec<LuaRuntime>,
    reload_accum: f32,
}

/// Where scripts and assets live: next to the scene's folder (a workspace or exported game) first,
/// then the engine folder.
struct Roots {
    project: PathBuf,
    engine: PathBuf,
}

impl Roots {
    fn resolve(&self, rel: &str) -> PathBuf {
        let p = PathBuf::from(rel);
        if p.is_absolute() {
            return p;
        }
        for base in [&self.project, &self.engine] {
            let c = base.join(rel);
            if c.exists() {
                return c;
            }
        }
        self.project.join(rel)
    }

    fn asset_root(&self) -> PathBuf {
        let pa = self.project.join("assets");
        let has_files = std::fs::read_dir(&pa)
            .map(|rd| rd.flatten().any(|e| e.path().is_file() || std::fs::read_dir(e.path()).map(|mut r| r.next().is_some()).unwrap_or(false)))
            .unwrap_or(false);
        if has_files {
            pa
        } else {
            self.engine.join("assets")
        }
    }
}

fn main() {
    let args: Vec<String> = std::env::args().collect();

    if let Some(pos) = args.iter().position(|a| a == "--validate-wgsl") {
        let target = args.get(pos + 1).expect("Missing WGSL file path");
        match std::fs::read_to_string(target).map_err(|e| e.to_string()).and_then(|s| validate_wgsl_source(&s)) {
            Ok(eps) => {
                println!("{}", serde_json::json!({ "ok": true, "entry_points": eps, "file": target }));
                std::process::exit(0);
            }
            Err(err) => {
                println!("{}", serde_json::json!({ "ok": false, "error": err, "file": target }));
                std::process::exit(1);
            }
        }
    }

    if let Some(pos) = args.iter().position(|a| a == "--validate-lua") {
        let target = args.get(pos + 1).expect("Missing Lua file path");
        match lua_runtime::validate_lua_file(&PathBuf::from(target)) {
            Ok(()) => {
                println!("{}", serde_json::json!({ "ok": true, "file": target }));
                std::process::exit(0);
            }
            Err(err) => {
                println!("{}", serde_json::json!({ "ok": false, "error": err, "file": target }));
                std::process::exit(1);
            }
        }
    }

    let engine_root = std::env::current_dir()
        .ok()
        .filter(|d| d.join("scenes").exists() || d.join("scripts").exists())
        .or_else(|| std::env::current_exe().ok().and_then(|e| e.parent().map(|p| p.to_path_buf())))
        .unwrap_or_else(|| PathBuf::from(env!("CARGO_MANIFEST_DIR")));
    let scene_path = args
        .iter()
        .position(|a| a == "--scene")
        .and_then(|i| args.get(i + 1))
        .map(PathBuf::from)
        .unwrap_or_else(|| engine_root.join("scenes").join("default_scene.json"));
    let scene_path = std::fs::canonicalize(&scene_path).map(strip_unc).unwrap_or(scene_path);
    let project_root = scene_path
        .parent()
        .and_then(|p| if p.file_name().map(|f| f == "scenes").unwrap_or(false) { p.parent() } else { Some(p) })
        .map(|p| p.to_path_buf())
        .unwrap_or_else(|| engine_root.clone());
    let roots = Roots { project: project_root, engine: engine_root.clone() };

    let mut manifest = load_scene_manifest(&scene_path).unwrap_or_else(|e| {
        eprintln!("[CodeForge Engine] {}", e);
        std::process::exit(1);
    });
    // --quality low|medium|high|ultra overrides the scene's graphics preset (player settings menus, benchmarks).
    if let Some(q) = args.iter().position(|a| a == "--quality").and_then(|i| args.get(i + 1)) {
        let mut g = manifest.graphics.clone().unwrap_or_default();
        g.merge(&scene::GraphicsSettings { preset: Some(q.to_lowercase()), ..Default::default() });
        manifest.graphics = Some(g);
    }

    if args.iter().any(|a| a == "--headless-test") {
        run_headless_verification(manifest, &roots);
        return;
    }

    if let Some(pos) = args.iter().position(|a| a == "--lua-smoke") {
        let frames = args.get(pos + 1).and_then(|s| s.parse::<usize>().ok()).unwrap_or(600);
        run_lua_smoke(&manifest, &roots, frames, &args);
        return;
    }

    let lua_runtimes = init_lua_runtimes(&manifest, &roots);
    let asset_root = roots.asset_root();
    let title = if manifest.window_title.is_empty() { format!("CodeForge Engine — {}", manifest.name) } else { manifest.window_title.clone() };
    let three = manifest.light_units.eq_ignore_ascii_case("three");

    let res = {
        let mut r = manifest.resolution.unwrap_or([1280, 720]);
        if let Some(i) = args.iter().position(|a| a == "--resolution") {
            if let Some((w, h)) = args.get(i + 1).and_then(|v| v.split_once('x')) {
                if let (Ok(w), Ok(h)) = (w.parse(), h.parse()) {
                    r = [w, h];
                }
            }
        }
        [r[0].max(320), r[1].max(200)]
    };
    let win_mode = {
        let m = if args.iter().any(|a| a == "--fullscreen") { "borderless".to_string() } else { manifest.window_mode.clone().unwrap_or_default().to_lowercase() };
        match m.as_str() {
            "borderless" => bevy::window::WindowMode::BorderlessFullscreen(bevy::window::MonitorSelection::Current),
            "fullscreen" => bevy::window::WindowMode::Fullscreen(bevy::window::MonitorSelection::Current, bevy::window::VideoModeSelection::Current),
            _ => bevy::window::WindowMode::Windowed,
        }
    };
    let shadow_size = manifest.shadow_map_size.unwrap_or(2048).clamp(512, 8192).next_power_of_two() as usize;
    let shadow_dist = manifest.shadow_distance.unwrap_or(manifest.camera_far.min(100.0));
    let no_vsync = args.iter().any(|a| a == "--no-vsync") || !manifest.vsync;
    let deferred = manifest.graphics.as_ref().and_then(|g| g.ssr).unwrap_or(false);
    let audio_buses = {
        let a = manifest.audio.clone().unwrap_or_default();
        let g = |k: &str| a.get(k).copied().unwrap_or(1.0).clamp(0.0, 1.0);
        world::AudioBuses { master: g("master"), music: g("music"), sfx: g("sfx") }
    };
    let mut app = App::new();
    if deferred {
        // Screen-space reflections read the deferred G-buffer.
        app.insert_resource(bevy::pbr::DefaultOpaqueRendererMethod::deferred());
    }
    app.set_error_handler(bevy::ecs::error::warn);
    app.add_plugins(
        DefaultPlugins
            .set(WindowPlugin {
                primary_window: Some(Window {
                    title,
                    resolution: (res[0], res[1]).into(),
                    mode: win_mode,
                    present_mode: if no_vsync { bevy::window::PresentMode::AutoNoVsync } else { bevy::window::PresentMode::AutoVsync },
                    ..default()
                }),
                ..default()
            })
            .set(AssetPlugin { file_path: asset_root.to_string_lossy().to_string(), ..default() }),
    )
    // Benchmarks run in a window that may not have focus; Bevy throttles unfocused windows, so run uncapped.
    .insert_resource(if args.iter().any(|a| a == "--bench-fps") { bevy::winit::WinitSettings::continuous() } else { bevy::winit::WinitSettings::game() })
    .add_plugins(MaterialPlugin::<CodeForgeMaterial>::default())
    .add_plugins(bevy::render::diagnostic::RenderDiagnosticsPlugin)
    .add_plugins(bevy::diagnostic::FrameTimeDiagnosticsPlugin::default())
    .add_systems(Update, fps_overlay)
    .add_plugins(RapierPhysicsPlugin::<NoUserData>::default())
    .insert_resource(ClearColor(Color::srgb(manifest.sky_color[0], manifest.sky_color[1], manifest.sky_color[2])))
    .insert_resource(GlobalAmbientLight {
        color: manifest.ambient_color.map(|c| Color::srgb(c[0], c[1], c[2])).unwrap_or(Color::WHITE),
        brightness: if three { manifest.ambient_light / std::f32::consts::PI } else { manifest.ambient_light * 500.0 },
        affects_lightmapped_meshes: true,
    })
    .insert_resource(EngineSettings { three_units: three, quit: false })
    .insert_resource(world::DeferredMode(deferred))
    .insert_resource(world::CurrentGraphics(manifest.graphics.clone().unwrap_or_default()))
    .insert_resource(LoadedScene { manifest })
    .insert_resource(Rng(0x2545F4914F6CDD1D))
    .init_resource::<NameIndex>()
    .init_resource::<UiIndex>()
    .init_resource::<SoundIndex>()
    .init_resource::<SoundCache>()
    .insert_resource(audio_buses)
    .init_resource::<ParticleCache>()
    .insert_resource(bevy::light::DirectionalLightShadowMap { size: shadow_size })
    .insert_resource(ShadowDistance(shadow_dist))
    .init_resource::<UiEvents>()
    .init_resource::<ScriptCamera>()
    .init_resource::<CursorState>()
    .init_resource::<PendingCommands>()
    .init_resource::<HitCache>()
    .init_resource::<TrackedNodes>()
    .init_resource::<AnimInfo>()
    .init_resource::<AnimGraphCache>()
    .init_resource::<RainState>()
    .init_resource::<PendingSkybox>()
    .init_resource::<ErrorLog>()
    .insert_non_send(LuaEngineResource { runtimes: lua_runtimes, reload_accum: 0.0 })
    .add_systems(Startup, setup_world)
    .add_systems(
        Update,
        (
            collect_ui_events,
            fps_camera_controls,
            controller::update_controllers,
            publish_controllers,
            gather_and_tick_lua,
            apply_commands,
            forward_rapier_collisions,
            fit_models,
            drive_animations,
            update_particles,
            update_tracked_nodes,
            update_rain,
            build_skybox,
            freeze_environment_maps,
            cull_by_distance,
            world::update_lods,
            weapon_kick_recovery,
            show_errors,
            quit_if_asked,
        )
            .chain(),
    )
    .add_systems(Last, update_hitboxes)
    .insert_resource(parse_auto_shot(&args))
    .insert_resource(parse_bench_fps(&args))
    .add_systems(PreUpdate, auto_press.after(bevy::input::InputSystems))
    .add_systems(Update, auto_shot.before(gather_and_tick_lua))
    .add_systems(Update, bench_fps_tick.after(quit_if_asked))
    .add_systems(First, bench_frame_begin)
    .add_systems(Last, bench_frame_end.after(update_hitboxes))
    .run();
}

/// canonicalize() on Windows returns \?\C:\...; Bevy and Lua want a plain path.
fn strip_unc(p: PathBuf) -> PathBuf {
    let s = p.to_string_lossy().to_string();
    match s.strip_prefix(r"\\?\") {
        Some(rest) => PathBuf::from(rest),
        None => p,
    }
}

/// --screenshot PATH [--shot-time SECONDS] [--click ID@FRAME] [--press KEY@F[-G]]...: run, save one frame, quit.
#[derive(Resource)]
struct AutoShot {
    path: Option<String>,
    at: f32,
    taken: bool,
    clicks: Vec<(String, f32)>,
    presses: Vec<(String, f32, f32)>,
}

fn auto_shot(mut commands: Commands, time: Res<Time>, mut shot: ResMut<AutoShot>, mut ui: ResMut<UiEvents>, mut exit: MessageWriter<AppExit>, mut done_at: Local<f32>, mut frame: Local<u32>) {
    let t = time.elapsed_secs();
    *frame += 1;
    // --click ID@F: frame numbers, like --lua-smoke.
    let f = *frame as f32;
    let clicks: Vec<String> = shot.clicks.iter().filter(|c| c.1 == f).map(|c| c.0.clone()).collect();
    ui.clicked.extend(clicks);
    if let Some(p) = shot.path.clone() {
        if !shot.taken && t >= shot.at {
            shot.taken = true;
            *done_at = t;
            commands.spawn(bevy::render::view::window::screenshot::Screenshot::primary_window()).observe(bevy::render::view::window::screenshot::save_to_disk(p));
        }
        if shot.taken && t > *done_at + 1.5 {
            exit.write(AppExit::Success);
        }
    }
}

/// The KeyCode for a Lua key name ("W", "Space", "F3"...), the reverse of key_name.
fn key_code(name: &str) -> Option<KeyCode> {
    use KeyCode::*;
    const ALL: [KeyCode; 53] = [
        KeyA, KeyB, KeyC, KeyD, KeyE, KeyF, KeyG, KeyH, KeyI, KeyJ, KeyK, KeyL, KeyM, KeyN, KeyO, KeyP, KeyQ, KeyR, KeyS,
        KeyT, KeyU, KeyV, KeyW, KeyX, KeyY, KeyZ, Digit0, Digit1, Digit2, Digit3, Digit4, Digit5, Digit6, Digit7, Digit8,
        Digit9, Space, ShiftLeft, ControlLeft, AltLeft, Escape, Enter, Tab, Backspace, ArrowUp, ArrowDown, ArrowLeft,
        ArrowRight, F1, F2, F3, F4, F5,
    ];
    ALL.into_iter().find(|k| key_name(*k) == Some(name))
}

/// --press KEY@F[-G] in screenshot mode: the same frame numbers and key names as --lua-smoke (mouse buttons too).
fn auto_press(shot: Res<AutoShot>, mut frame: Local<u32>, mut keys: ResMut<ButtonInput<KeyCode>>, mut mouse: ResMut<ButtonInput<MouseButton>>) {
    *frame += 1;
    let f = *frame as f32;
    for (k, a, b) in &shot.presses {
        let held = f >= *a && f <= *b;
        let btn = match k.as_str() {
            "MouseLeft" => Some(MouseButton::Left),
            "MouseRight" => Some(MouseButton::Right),
            "MouseMiddle" => Some(MouseButton::Middle),
            _ => None,
        };
        if let Some(bt) = btn {
            if held {
                mouse.press(bt);
            } else if f > *b && mouse.pressed(bt) {
                mouse.release(bt);
            }
            continue;
        }
        let Some(code) = key_code(k) else { continue };
        if held {
            keys.press(code);
        } else if f > *b && keys.pressed(code) {
            keys.release(code);
        }
    }
}

fn parse_auto_shot(args: &[String]) -> AutoShot {
    let get = |flag: &str| args.iter().position(|a| a == flag).and_then(|i| args.get(i + 1)).cloned();
    let mut clicks = Vec::new();
    let mut presses = Vec::new();
    for (i, a) in args.iter().enumerate() {
        if let Some(v) = args.get(i + 1) {
            let (k, r) = v.split_once('@').unwrap_or((v.as_str(), "0"));
            if a == "--click" {
                clicks.push((k.to_string(), r.parse().unwrap_or(0.0)));
            } else if a == "--press" {
                // Frames, like --lua-smoke: "W@5" taps on frame 5, "W@5-80" holds from frame 5 to 80.
                let (x, y) = r.split_once('-').map(|(x, y)| (x.parse().unwrap_or(0.0), y.parse().unwrap_or(0.0))).unwrap_or_else(|| {
                    let x = r.parse().unwrap_or(0.0);
                    (x, x)
                });
                presses.push((k.to_string(), x, y));
            }
        }
    }
    AutoShot { path: get("--screenshot"), at: get("--shot-time").and_then(|s| s.parse().ok()).unwrap_or(4.0), taken: false, clicks, presses }
}

/// The scene's starting volumes, so cf.get_volume answers them from the first frame.
fn seed_bus_volumes(rt: &LuaRuntime, manifest: &SceneManifest) {
    if let (Some(a), Ok(mut g)) = (&manifest.audio, rt.shared.lock()) {
        for (k, v) in a {
            g.bus_volumes.insert(k.to_lowercase(), v.clamp(0.0, 1.0));
        }
    }
}

fn init_lua_runtimes(manifest: &SceneManifest, roots: &Roots) -> Vec<LuaRuntime> {
    let mut out = Vec::new();
    for rel in &manifest.lua_scripts {
        let p = roots.resolve(rel);
        match LuaRuntime::new(p.clone(), roots.asset_root()) {
            // on_start's commands stay queued in the runtime and are applied on the first frame
            Ok(rt) => {
                seed_bus_volumes(&rt, manifest);
                out.push(rt)
            }
            Err(e) => eprintln!("[Lua Init Error] {}: {}", p.display(), e),
        }
    }
    out
}

/// Scene-file entity -> the same SpawnOpts cf.spawn uses.
fn scene_entity_opts(ent: &SceneEntity) -> SpawnOpts {
    let mut o = SpawnOpts::default();
    o.lods = ent.lods.iter().filter(|l| l.dist > 0.0).map(|l| (l.model.clone(), l.dist)).collect();
    o.lods.sort_by(|a, b| a.1.total_cmp(&b.1));
    o.pos = ent.position;
    o.rot = ent.rotation;
    o.visible = ent.visible;
    o.parent = ent.parent.clone();
    o.color = ent.color;
    o.emissive = ent.emissive.map(|e| [e[0], e[1], e[2]]);
    o.emissive_strength = ent.emissive_strength;
    o.roughness = ent.roughness;
    o.metallic = ent.metallic;
    o.unlit = ent.unlit;
    o.opacity = ent.opacity;
    o.additive = ent.additive;
    o.double_sided = ent.double_sided;
    o.texture = ent.texture.clone();
    o.normal_map = ent.normal_map.clone();
    o.ao_map = ent.ao_map.clone();
    o.uv_repeat = ent.uv_repeat.unwrap_or([1.0, 1.0]);
    o.physics = ent.physics.clone();
    o.mass = ent.mass.unwrap_or(10.0);
    o.restitution = ent.restitution;
    o.friction = ent.friction;
    o.gravity_scale = ent.gravity_scale;
    o.is_sensor = ent.is_sensor || ent.kind == "trigger";
    o.hit = ent.hit && !ent.tags.iter().any(|t| t == "nohit");
    o.cast_shadows = ent.shadows;
    o.shader = ent.shader.clone();
    o.anim = ent.anim.clone();
    match ent.kind.as_str() {
        "glb" | "model" => {
            o.kind = "model".into();
            o.model = ent.glb_path.clone();
            o.scale = ent.scale;
            o.fit_height = ent.fit_height;
            o.fit_max = ent.fit_max;
            o.ground = ent.ground;
        }
        "point_light" | "spot_light" | "directional_light" => {
            o.kind = "light".into();
            let kind = ent.kind.trim_end_matches("_light").to_string();
            let default_i = match kind.as_str() {
                "spot" => 80_000.0,
                "directional" => 14_000.0,
                _ => 45_000.0,
            };
            o.light = Some(LightOpts {
                shadows: ent.light_shadows.unwrap_or(kind == "directional"),
                color: [ent.color[0], ent.color[1], ent.color[2]],
                intensity: ent.light_intensity.unwrap_or(default_i),
                range: ent.light_range.unwrap_or(if kind == "spot" { 28.0 } else { 20.0 }),
                angle: ent.light_angle.unwrap_or(0.6),
                penumbra: ent.light_penumbra.unwrap_or(0.2),
                kind,
            });
        }
        "sprite_2d" => {
            o.kind = "plane".into();
            o.size = [ent.scale[0], ent.scale[1], 1.0];
            o.unlit = true;
            o.double_sided = true;
        }
        "trigger" => {
            o.kind = "box".into();
            o.size = ent.scale;
            o.visible = false;
        }
        "empty" => o.kind = "empty".into(),
        k => {
            o.kind = k.to_string();
            o.size = ent.scale;
            o.radius = ent.radius.unwrap_or((ent.scale[0] * 0.5).max(0.01));
            o.height = ent.height.unwrap_or(ent.scale[1]);
            o.inner = ent.inner.unwrap_or(0.0);
            if k == "capsule" {
                o.height = ent.height.unwrap_or((ent.scale[1] - ent.scale[0]).max(0.1));
            }
        }
    }
    o
}

fn setup_world(world: &mut World) {
    let mut manifest = world.resource::<LoadedScene>().manifest.clone();
    // Shadow budget: every shadowed directional light re-renders the whole scene into 4 cascades.
    // Only the first directional light (the sun/moon) casts shadows unless the scene says so.
    let mut first_dir = true;
    for ent in manifest.entities.iter_mut() {
        if ent.kind == "directional_light" && ent.light_shadows.is_none() {
            ent.light_shadows = Some(first_dir);
            first_dir = false;
        } else if ent.kind == "directional_light" && ent.light_shadows == Some(true) {
            first_dir = false;
        }
    }
    let three = world.resource::<EngineSettings>().three_units;
    let mut spawned_dir_light = false;
    let mut spawned_camera = false;

    let camera_bundle = |tf: Transform, yaw: f32, name: String| {
        (
            Camera3d::default(),
            Msaa::Off,
            bevy::anti_alias::fxaa::Fxaa::default(),
            Projection::Perspective(PerspectiveProjection {
                fov: manifest.camera_fov.to_radians(),
                near: manifest.camera_near,
                far: manifest.camera_far,
                ..default()
            }),
            tf,
            FpsCamera { yaw, pitch: -0.1 },
            NamedEntity(name),
            DistanceFog {
                color: Color::srgb(manifest.fog_color[0], manifest.fog_color[1], manifest.fog_color[2]),
                falloff: FogFalloff::ExponentialSquared { density: manifest.fog_density },
                ..default()
            },
        )
    };

    // camera first so anything parented to "camera" can find it
    for ent in &manifest.entities {
        if ent.kind == "player" {
            let tf = Transform::from_xyz(ent.position[0], ent.position[1], ent.position[2])
                .with_rotation(Quat::from_euler(EulerRot::YXZ, ent.rotation[1], -0.1, 0.0));
            let id = world.spawn(camera_bundle(tf, ent.rotation[1], ent.name.clone())).id();
            world.resource_mut::<NameIndex>().0.insert(ent.name.clone(), id);
            spawned_camera = true;
            break;
        }
    }
    if !spawned_camera {
        let tf = Transform::from_xyz(0.0, 4.0, 10.0).looking_at(Vec3::ZERO, Vec3::Y);
        world.spawn(camera_bundle(tf, 0.0, "default_camera".into()));
    }
    {
        let mut q = world.query_filtered::<Entity, With<FpsCamera>>();
        let cam = q.iter(world).next().unwrap();
        let tm = match manifest.tonemapping.as_deref() {
            Some("none") => Tonemapping::None,
            Some("reinhard") => Tonemapping::Reinhard,
            Some("agx") => Tonemapping::AgX,
            Some("tony") | Some("tonymcmapface") => Tonemapping::TonyMcMapface,
            Some(_) => Tonemapping::AcesFitted,
            None => {
                if three {
                    Tonemapping::AcesFitted
                } else {
                    Tonemapping::TonyMcMapface
                }
            }
        };
        let mut ec = world.entity_mut(cam);
        ec.insert(tm);
        // Bevy exposure = 2^-ev100 / 1.2, so three.js toneMappingExposure x  ->  ev100 = -log2(1.2 * x).
        let from_mult = manifest.exposure.filter(|x| *x > 0.0).map(|x| -(1.2 * x).log2());
        if let Some(ev) = from_mult.or(manifest.exposure_ev100).or(if three { Some(-0.263) } else { None }) {
            ec.insert(bevy::camera::Exposure { ev100: ev });
        }
        if let Some(b) = manifest.bloom.filter(|b| *b > 0.0) {
            ec.insert(bevy::post_process::bloom::Bloom { intensity: b, ..bevy::post_process::bloom::Bloom::NATURAL });
        }
    }

    let mut audio_parents: Vec<(Entity, String)> = Vec::new();
    for ent in &manifest.entities {
        match ent.kind.as_str() {
            "player" => continue,
            "audio_source" => {
                let tf = Transform::from_xyz(ent.position[0], ent.position[1], ent.position[2]);
                let mut ac = world.spawn((NamedEntity(ent.name.clone()), tf, Visibility::Inherited));
                if let Some(ap) = &ent.audio_path {
                    let handle: Handle<AudioSource> = ac.world().resource::<AssetServer>().load(ap.clone());
                    let sb = world::SoundBus::new(ent.audio_bus.as_deref(), ap, ent.audio_volume.clamp(0.0, 2.0));
                    let v = sb.volume(ac.world().resource::<world::AudioBuses>());
                    ac.insert((
                        sb,
                        AudioPlayer::new(handle),
                        PlaybackSettings {
                            mode: if ent.audio_loop { bevy::audio::PlaybackMode::Loop } else { bevy::audio::PlaybackMode::Once },
                            volume: bevy::audio::Volume::Linear(v),
                            spatial: ent.audio_spatial,
                            ..default()
                        },
                    ));
                }
                let id = ac.id();
                world.resource_mut::<NameIndex>().0.insert(ent.name.clone(), id);
                if let Some(p) = &ent.parent {
                    audio_parents.push((id, p.clone()));
                }
            }
            _ => {
                if ent.kind == "directional_light" {
                    spawned_dir_light = true;
                }
                let mut o = scene_entity_opts(ent);
                // parents may be declared later in the file: attach after everything exists
                let parent = o.parent.take();
                let id = spawn_object(world, &ent.name, &o);
                if let Some(p) = parent {
                    audio_parents.push((id, p));
                }
            }
        }
    }
    for (child, parent_name) in audio_parents {
        let p = if parent_name == "camera" {
            let mut q = world.query_filtered::<Entity, With<FpsCamera>>();
            q.iter(world).next()
        } else {
            world.resource::<NameIndex>().0.get(&parent_name).copied()
        };
        if let Some(p) = p {
            world.entity_mut(p).add_child(child);
        }
    }

    if let Some(terr) = &manifest.terrain {
        spawn_terrain(world, terr);
    }

    for j in &manifest.joints {
        let idx = world.resource::<NameIndex>();
        if let (Some(&ea), Some(&eb)) = (idx.0.get(&j.body_a), idx.0.get(&j.body_b)) {
            let a1 = Vec3::from_array(j.anchor_a);
            let a2 = Vec3::from_array(j.anchor_b);
            let ax = Vec3::from_array(j.axis).normalize_or_zero();
            let axis = if ax.length_squared() > 0.01 { ax } else { Vec3::X };
            let joint: GenericJoint = match j.kind.as_str() {
                "fixed" => FixedJointBuilder::new().local_anchor1(a1).local_anchor2(a2).build().into(),
                "revolute" => RevoluteJointBuilder::new(axis).local_anchor1(a1).local_anchor2(a2).build().into(),
                "prismatic" => PrismaticJointBuilder::new(axis).local_anchor1(a1).local_anchor2(a2).build().into(),
                _ => SphericalJointBuilder::new().local_anchor1(a1).local_anchor2(a2).build().into(),
            };
            world.entity_mut(eb).insert(ImpulseJoint::new(ea, joint));
        }
    }

    if !spawned_dir_light && !three {
        world.spawn((
            DirectionalLight { illuminance: 14_000.0, shadow_maps_enabled: true, ..default() },
            Transform::from_xyz(12.0, 22.0, 14.0).looking_at(Vec3::ZERO, Vec3::Y),
        ));
    }

    if let Some(e) = manifest.environment_intensity {
        world.resource_mut::<PendingSkybox>().environment = e.max(0.0);
    }
    if let Some(sky) = manifest.skybox.clone() {
        set_skybox(world, Some(sky), manifest.skybox_brightness);
    }

    let hud_text = if manifest.default_hud {
        "CodeForge Engine | WASD Move | Right-Drag Look | E/Q Up/Down | Shift Fast"
    } else {
        ""
    };
    world.spawn((
        HudText,
        Text::new(hud_text),
        Node { position_type: PositionType::Absolute, top: Val::Px(10.0), left: Val::Px(12.0), ..default() },
        TextFont { font_size: FontSize::Px(16.0), ..default() },
        TextColor(Color::srgb(0.92, 0.96, 1.0)),
        GlobalZIndex(900),
    ));
    if manifest.default_hud {
        world.spawn((
            Text::new("+"),
            Node { position_type: PositionType::Absolute, left: Val::Percent(49.6), top: Val::Percent(48.2), ..default() },
            TextFont { font_size: FontSize::Px(22.0), ..default() },
            TextColor(Color::srgba(0.25, 1.0, 0.45, 0.85)),
        ));
    }
    world.spawn((
        ErrorText,
        Text::new(""),
        Node { position_type: PositionType::Absolute, bottom: Val::Px(8.0), left: Val::Px(10.0), max_width: Val::Percent(80.0), ..default() },
        TextFont { font_size: FontSize::Px(14.0), ..default() },
        TextColor(Color::srgb(1.0, 0.42, 0.42)),
        GlobalZIndex(1000),
    ));
    // Draw distances from the scene file.
    let culls: Vec<(String, f32)> = manifest.entities.iter().filter_map(|e| e.cull_distance.filter(|d| *d > 0.0).map(|d| (e.name.clone(), d))).collect();
    for (n, d) in culls {
        if let Some(e) = world.resource::<NameIndex>().0.get(&n).copied() {
            world.entity_mut(e).insert(CullDistance { dist: d, culled: false });
        }
    }
    // Camera effects last, so the directional lights exist for volumetric fog.
    world::apply_graphics(world);
}

fn spawn_terrain(world: &mut World, terr: &TerrainData) {
    let n = terr.grid_size.max(2);
    if terr.heights.len() != n * n {
        return;
    }
    let half = terr.world_size * 0.5;
    let step = terr.world_size / (n - 1) as f32;
    let mut positions: Vec<[f32; 3]> = Vec::with_capacity(n * n);
    let mut normals: Vec<[f32; 3]> = Vec::with_capacity(n * n);
    let mut colors: Vec<[f32; 4]> = Vec::with_capacity(n * n);
    let mut uvs: Vec<[f32; 2]> = Vec::with_capacity(n * n);
    for rz in 0..n {
        for cx in 0..n {
            let h = terr.heights[rz * n + cx];
            positions.push([-half + cx as f32 * step, h, -half + rz as f32 * step]);
            let hl = terr.heights[rz * n + cx.saturating_sub(1)];
            let hr = terr.heights[rz * n + (cx + 1).min(n - 1)];
            let hd = terr.heights[rz.saturating_sub(1) * n + cx];
            let hu = terr.heights[(rz + 1).min(n - 1) * n + cx];
            normals.push(Vec3::new(hl - hr, 2.0 * step, hd - hu).normalize_or_zero().to_array());
            colors.push(if h < 1.2 { [0.24, 0.42, 0.22, 1.0] } else if h < 4.0 { [0.44, 0.42, 0.38, 1.0] } else { [0.86, 0.89, 0.94, 1.0] });
            uvs.push([cx as f32 / (n - 1) as f32, rz as f32 / (n - 1) as f32]);
        }
    }
    let mut indices: Vec<u32> = Vec::with_capacity((n - 1) * (n - 1) * 6);
    for rz in 0..(n - 1) {
        for cx in 0..(n - 1) {
            let i0 = (rz * n + cx) as u32;
            let i1 = i0 + 1;
            let i2 = i0 + n as u32;
            let i3 = i2 + 1;
            indices.extend_from_slice(&[i0, i2, i1, i1, i2, i3]);
        }
    }
    let mut mesh = Mesh::new(PrimitiveTopology::TriangleList, default());
    mesh.insert_attribute(Mesh::ATTRIBUTE_POSITION, positions);
    mesh.insert_attribute(Mesh::ATTRIBUTE_NORMAL, normals);
    mesh.insert_attribute(Mesh::ATTRIBUTE_COLOR, colors);
    mesh.insert_attribute(Mesh::ATTRIBUTE_UV_0, uvs);
    mesh.insert_indices(Indices::U32(indices));
    let mesh_h = world.resource_mut::<Assets<Mesh>>().add(mesh);
    let mat_h = world.resource_mut::<Assets<StandardMaterial>>().add(StandardMaterial { base_color: Color::WHITE, perceptual_roughness: 0.88, metallic: 0.02, ..default() });
    let mut hf_heights = vec![0.0f32; n * n];
    for rz in 0..n {
        for cx in 0..n {
            hf_heights[cx * n + rz] = terr.heights[rz * n + cx];
        }
    }
    let hf_col = Collider::heightfield(hf_heights, n, n, Vec3::new(terr.world_size, 1.0, terr.world_size));
    let id = world
        .spawn((NamedEntity("terrain".to_string()), Hittable, Mesh3d(mesh_h), MeshMaterial3d(mat_h), Transform::default(), RigidBody::Fixed, hf_col, Friction::coefficient(0.85)))
        .id();
    world.resource_mut::<NameIndex>().0.insert("terrain".into(), id);
}

fn fps_camera_controls(
    time: Res<Time>,
    scene: Res<LoadedScene>,
    script_cam: Res<ScriptCamera>,
    keys: Res<ButtonInput<KeyCode>>,
    mouse_btns: Res<ButtonInput<MouseButton>>,
    mouse_motion: Res<AccumulatedMouseMotion>,
    mut q: Query<(&mut Transform, &mut FpsCamera)>,
    controllers: Query<&controller::CharController>,
) {
    if script_cam.active || !scene.manifest.fly_camera || controllers.iter().any(|c| c.camera && c.enabled) {
        return;
    }
    let dt = time.delta_secs();
    let look_delta = if mouse_btns.pressed(MouseButton::Right) { mouse_motion.delta } else { Vec2::ZERO };
    for (mut tf, mut cam) in &mut q {
        cam.yaw -= look_delta.x * 0.004;
        cam.pitch = (cam.pitch - look_delta.y * 0.004).clamp(-1.45, 1.45);
        tf.rotation = Quat::from_euler(EulerRot::YXZ, cam.yaw, cam.pitch, 0.0);
        let forward = *tf.forward();
        let right = *tf.right();
        let mut dir = Vec3::ZERO;
        if keys.pressed(KeyCode::KeyW) {
            dir += forward;
        }
        if keys.pressed(KeyCode::KeyS) {
            dir -= forward;
        }
        if keys.pressed(KeyCode::KeyD) {
            dir += right;
        }
        if keys.pressed(KeyCode::KeyA) {
            dir -= right;
        }
        if keys.pressed(KeyCode::KeyE) {
            dir += Vec3::Y;
        }
        if keys.pressed(KeyCode::KeyQ) {
            dir -= Vec3::Y;
        }
        if dir.length_squared() > 0.0 {
            let speed = if keys.pressed(KeyCode::ShiftLeft) { 14.0 } else { 7.0 };
            tf.translation += dir.normalize() * speed * dt;
        }
    }
}

/// Copies every controller's state into the Lua runtimes for cf.controller_state.
fn publish_controllers(q: Query<(&NamedEntity, &Transform, &controller::CharController)>, lua_res: NonSendMut<LuaEngineResource>) {
    let mut m = HashMap::new();
    for (n, tf, c) in &q {
        m.insert(n.0.clone(), controller::controller_info(tf, c));
    }
    for rt in &lua_res.runtimes {
        if let Ok(mut g) = rt.shared.lock() {
            if !(g.controllers.is_empty() && m.is_empty()) {
                g.controllers = m.clone();
            }
        }
    }
}

fn forward_rapier_collisions(mut collision_events: MessageReader<CollisionEvent>, names: Query<&NamedEntity>, mut lua_res: NonSendMut<LuaEngineResource>, mut pending: ResMut<PendingCommands>) {
    for ev in collision_events.read() {
        if let CollisionEvent::Started(e1, e2, _) = ev {
            let n1 = names.get(*e1).map(|n| n.0.as_str()).unwrap_or("unknown");
            let n2 = names.get(*e2).map(|n| n.0.as_str()).unwrap_or("unknown");
            for rt in &mut lua_res.runtimes {
                pending.0.extend(rt.notify_collision(n1, n2));
            }
        }
    }
}

pub fn key_name(k: KeyCode) -> Option<&'static str> {
    use KeyCode::*;
    Some(match k {
        KeyA => "A", KeyB => "B", KeyC => "C", KeyD => "D", KeyE => "E", KeyF => "F", KeyG => "G", KeyH => "H",
        KeyI => "I", KeyJ => "J", KeyK => "K", KeyL => "L", KeyM => "M", KeyN => "N", KeyO => "O", KeyP => "P",
        KeyQ => "Q", KeyR => "R", KeyS => "S", KeyT => "T", KeyU => "U", KeyV => "V", KeyW => "W", KeyX => "X",
        KeyY => "Y", KeyZ => "Z",
        Digit0 => "0", Digit1 => "1", Digit2 => "2", Digit3 => "3", Digit4 => "4", Digit5 => "5", Digit6 => "6",
        Digit7 => "7", Digit8 => "8", Digit9 => "9",
        Space => "Space", ShiftLeft | ShiftRight => "Shift", ControlLeft | ControlRight => "Ctrl", AltLeft | AltRight => "Alt",
        Escape => "Escape", Enter | NumpadEnter => "Enter", Tab => "Tab", Backspace => "Backspace",
        ArrowUp => "Up", ArrowDown => "Down", ArrowLeft => "Left", ArrowRight => "Right",
        F1 => "F1", F2 => "F2", F3 => "F3", F4 => "F4", F5 => "F5",
        _ => return None,
    })
}

#[allow(clippy::too_many_arguments)]
fn gather_and_tick_lua(
    time: Res<Time>,
    input: (Res<ButtonInput<KeyCode>>, Res<ButtonInput<MouseButton>>, Res<AccumulatedMouseMotion>, Res<AccumulatedMouseScroll>),
    windows: Query<&Window, With<PrimaryWindow>>,
    cam_q: Query<&Transform, With<FpsCamera>>,
    named_q: Query<(&NamedEntity, &Transform), Without<FpsCamera>>,
    bounds_q: Query<(&NamedEntity, &FittedBounds)>,
    state: (Res<HitCache>, Res<TrackedNodes>, Res<AnimInfo>, ResMut<UiEvents>, ResMut<CursorState>),
    mut lua_res: NonSendMut<LuaEngineResource>,
    mut pending: ResMut<PendingCommands>,
    mut errlog: ResMut<ErrorLog>,
    pads: Query<&bevy::input::gamepad::Gamepad>,
) {
    let (keys, mouse_btns, motion, scroll) = input;
    let (hits, tracked, anim, mut ui_ev, mut cursor) = state;
    let dt = time.delta_secs().min(0.1);
    lua_res.reload_accum += dt;
    let check_reload = lua_res.reload_accum >= 0.5;
    if check_reload {
        lua_res.reload_accum = 0.0;
    }

    let mut pressed = HashSet::new();
    let mut just = HashSet::new();
    let mut released = HashSet::new();
    for k in keys.get_pressed() {
        if let Some(n) = key_name(*k) {
            pressed.insert(n.to_string());
        }
    }
    for k in keys.get_just_pressed() {
        if let Some(n) = key_name(*k) {
            just.insert(n.to_string());
        }
    }
    for k in keys.get_just_released() {
        if let Some(n) = key_name(*k) {
            released.insert(n.to_string());
        }
    }
    for (b, n) in [(MouseButton::Left, "MouseLeft"), (MouseButton::Right, "MouseRight"), (MouseButton::Middle, "MouseMiddle")] {
        if mouse_btns.pressed(b) {
            pressed.insert(n.to_string());
        }
        if mouse_btns.just_pressed(b) {
            just.insert(n.to_string());
        }
        if mouse_btns.just_released(b) {
            released.insert(n.to_string());
        }
    }
    // Gamepad: buttons join the key names ("PadA", "PadStart", ...), sticks via cf.get_gamepad().
    let mut pad_axes: Option<[f32; 6]> = None;
    if let Some(pad) = pads.iter().next() {
        use bevy::input::gamepad::GamepadButton as B;
        for (b, n) in [
            (B::South, "PadA"), (B::East, "PadB"), (B::West, "PadX"), (B::North, "PadY"),
            (B::LeftTrigger, "PadLB"), (B::RightTrigger, "PadRB"), (B::LeftTrigger2, "PadLT"), (B::RightTrigger2, "PadRT"),
            (B::Select, "PadBack"), (B::Start, "PadStart"), (B::LeftThumb, "PadLS"), (B::RightThumb, "PadRS"),
            (B::DPadUp, "PadUp"), (B::DPadDown, "PadDown"), (B::DPadLeft, "PadLeft"), (B::DPadRight, "PadRight"),
        ] {
            if pad.pressed(b) {
                pressed.insert(n.to_string());
            }
            if pad.just_pressed(b) {
                just.insert(n.to_string());
            }
            if pad.just_released(b) {
                released.insert(n.to_string());
            }
        }
        let (l, r) = (pad.left_stick(), pad.right_stick());
        let lt = pad.get(B::LeftTrigger2).unwrap_or(0.0);
        let rt = pad.get(B::RightTrigger2).unwrap_or(0.0);
        pad_axes = Some([l.x, l.y, r.x, r.y, lt, rt]);
    }
    let (screen, focused) = windows.single().map(|w| ([w.width(), w.height()], w.focused)).unwrap_or(([1280.0, 720.0], true));
    if cursor.locked && !focused {
        // alt-tab: release the mouse and tell the script (it usually pauses)
        cursor.locked = false;
        pending.0.push(LuaCommand::SetCursorLocked(false));
    }
    let wheel = match scroll.unit {
        MouseScrollUnit::Line => scroll.delta.y,
        MouseScrollUnit::Pixel => scroll.delta.y / 40.0,
    };

    let mut pos_snap: HashMap<String, [f32; 3]> = HashMap::new();
    for (n, tf) in &named_q {
        pos_snap.insert(n.0.clone(), tf.translation.to_array());
    }
    let bounds: HashMap<String, [f32; 3]> = bounds_q.iter().map(|(n, b)| (n.0.clone(), b.0)).collect();

    let mut cam_pos = [0.0, 1.7, 0.0];
    let mut cam_fwd = [0.0, 0.0, -1.0];
    if let Ok(ctf) = cam_q.single() {
        cam_pos = ctf.translation.to_array();
        cam_fwd = ctf.forward().to_array();
    }
    let crosshair = lua_runtime::raycast_boxes(&hits.snapshot, cam_pos, cam_fwd, 120.0, &Default::default()).into_iter().next().map(|(n, t, p, _)| (n, t, p));

    let clicked = std::mem::take(&mut ui_ev.clicked);
    for rt in &mut lua_res.runtimes {
        if check_reload {
            rt.check_hot_reload();
        }
        if let Ok(mut g) = rt.shared.lock() {
            g.entity_positions = pos_snap.clone();
            g.camera_pos = cam_pos;
            g.camera_forward = cam_fwd;
            g.crosshair_hit = crosshair.clone();
            g.pressed_keys = pressed.clone();
            g.just_pressed_keys = just.clone();
            g.just_released_keys = released.clone();
            g.mouse_delta = [motion.delta.x, motion.delta.y];
            g.gamepad = pad_axes;
            g.mouse_wheel = wheel;
            g.cursor_locked = cursor.locked;
            g.screen = screen;
            g.ui_clicked = clicked.clone();
            g.ui_hovered = ui_ev.hovered.clone();
            g.bounds = bounds.clone();
            g.node_positions = tracked.positions.clone();
            g.anim_names = anim.names.clone();
            g.anim_finished = anim.finished.clone();
            g.hitboxes = hits.snapshot.clone();
        }
        let cmds = rt.tick(dt);
        // cursor lock state is visible to the script on the same frame it asks for it
        for c in &cmds {
            if let LuaCommand::SetCursorLocked(l) = c {
                cursor.locked = *l;
            }
        }
        pending.0.extend(cmds);
        for e in rt.take_errors() {
            if !errlog.0.contains(&e) {
                errlog.0.push(e);
            }
        }
    }
}

fn show_errors(mut errlog: ResMut<ErrorLog>, mut q: Query<&mut Text, With<ErrorText>>, mut shown: Local<usize>) {
    if errlog.0.len() == *shown {
        return;
    }
    for e in errlog.0.iter().skip(*shown) {
        eprintln!("[CodeForge] {}", e);
    }
    if errlog.0.len() > 400 {
        let n = errlog.0.len() - 200;
        errlog.0.drain(0..n);
    }
    *shown = errlog.0.len();
    let last: Vec<String> = errlog.0.iter().rev().take(4).rev().cloned().collect();
    for mut t in &mut q {
        t.0 = last.join("\n");
    }
}

// ------------------------------------------------------------------------------------------
/// A spawned object's rough box for cf.raycast in --lua-smoke: primitives use their real size,
/// models their fit size (real model bounds need the renderer). Camera children, particles, lights and hit=false are left out.
struct SmokeShape {
    half: Vec3,
    offset: Vec3,
    rot: [f32; 3],
    scale: [f32; 3],
    visible: bool,
}

impl SmokeShape {
    fn from_opts(o: &SpawnOpts) -> Option<Self> {
        if !o.hit || o.parent.is_some() || o.light.is_some() || o.particle.is_some() || o.kind == "line" {
            return None;
        }
        let r = o.radius.max(0.001);
        let rmax = o.radius_top.map_or(r, |t| t.max(r));
        let mut offset = Vec3::ZERO;
        let half = if o.model.is_some() || o.kind == "model" {
            let h = if let Some(h) = o.fit_height {
                Vec3::new(h * 0.25, h * 0.5, h * 0.25)
            } else if let Some(m) = o.fit_max {
                Vec3::splat(m * 0.5)
            } else if let Some(l) = o.fit_length {
                Vec3::new(l * 0.1, l * 0.15, l * 0.5)
            } else {
                Vec3::splat(0.5)
            };
            if o.ground {
                offset.y = h.y;
            }
            h
        } else {
            match o.kind.as_str() {
                "sphere" | "octahedron" => Vec3::splat(r),
                "cylinder" | "cone" => Vec3::new(rmax, o.height.max(0.001) * 0.5, rmax),
                "capsule" => Vec3::new(r, o.height.max(0.001) * 0.5 + r, r),
                "plane" => Vec3::new(o.size[0] * 0.5, o.size[1] * 0.5, 0.01),
                "circle" | "ring" => Vec3::new(r, r, 0.01),
                _ => Vec3::from_array(o.size) * 0.5,
            }
        };
        Some(SmokeShape { half: half.max(Vec3::splat(0.005)), offset, rot: o.rot, scale: o.scale, visible: o.visible })
    }
}

fn smoke_hitboxes(shapes: &HashMap<String, SmokeShape>, positions: &HashMap<String, [f32; 3]>) -> Vec<lua_runtime::HitBox> {
    let mut out = Vec::with_capacity(shapes.len());
    for (name, s) in shapes {
        if !s.visible {
            continue;
        }
        let Some(p) = positions.get(name) else { continue };
        let q = Quat::from_euler(EulerRot::XYZ, s.rot[0], s.rot[1], s.rot[2]);
        let sc = Vec3::from_array(s.scale);
        let center = Vec3::from_array(*p) + q * (s.offset * sc);
        out.push(lua_runtime::HitBox {
            root: name.clone(),
            part: String::new(),
            center: center.to_array(),
            axes: [(q * Vec3::X).to_array(), (q * Vec3::Y).to_array(), (q * Vec3::Z).to_array()],
            half: (s.half * sc.abs()).to_array(),
        });
    }
    out
}

// --lua-smoke: run the scene's scripts headless for N frames and report errors + HUD state.
// Flags: --press KEY@F[-G] (hold KEY from frame F to G), --click ID@F, --mouse DX,DY@F[-G]

fn run_lua_smoke(manifest: &SceneManifest, roots: &Roots, frames: usize, args: &[String]) {
    struct Press {
        key: String,
        from: usize,
        to: usize,
    }
    let parse_at = |s: &str| -> (String, usize, usize) {
        let (k, r) = s.split_once('@').unwrap_or((s, "0"));
        let (a, b) = r.split_once('-').map(|(a, b)| (a.parse().unwrap_or(0), b.parse().unwrap_or(0))).unwrap_or_else(|| {
            let a = r.parse().unwrap_or(0);
            (a, a)
        });
        (k.to_string(), a, b.max(a))
    };
    let mut presses = Vec::new();
    let mut clicks = Vec::new();
    let mut mouse = Vec::new();
    let mut i = 0;
    while i < args.len() {
        match args[i].as_str() {
            "--press" => {
                if let Some(v) = args.get(i + 1) {
                    let (k, a, b) = parse_at(v);
                    presses.push(Press { key: k, from: a, to: b });
                }
            }
            "--click" => {
                if let Some(v) = args.get(i + 1) {
                    let (k, a, _) = parse_at(v);
                    clicks.push((k, a));
                }
            }
            "--mouse" => {
                if let Some(v) = args.get(i + 1) {
                    let (k, a, b) = parse_at(v);
                    let (dx, dy) = k.split_once(',').map(|(x, y)| (x.parse().unwrap_or(0.0), y.parse().unwrap_or(0.0))).unwrap_or((0.0, 0.0));
                    mouse.push(((dx, dy), a, b));
                }
            }
            _ => {}
        }
        i += 1;
    }

    let mut errors: Vec<String> = Vec::new();
    let mut runtimes = Vec::new();
    for rel in &manifest.lua_scripts {
        let p = roots.resolve(rel);
        match LuaRuntime::new(p.clone(), roots.asset_root()) {
            Ok(rt) => {
                seed_bus_volumes(&rt, &manifest);
                runtimes.push(rt)
            }
            Err(e) => errors.push(format!("{}: {}", p.display(), e)),
        }
    }
    if manifest.lua_scripts.is_empty() {
        errors.push("scene has no lua_scripts".into());
    }
    let mut logs: Vec<String> = Vec::new();
    let mut counts: HashMap<&'static str, usize> = HashMap::new();
    let mut positions: HashMap<String, [f32; 3]> = HashMap::new();
    let mut bounds: HashMap<String, [f32; 3]> = HashMap::new();
    let mut alive: HashSet<String> = HashSet::new();
    let mut ui: HashMap<String, (String, bool)> = HashMap::new();
    let mut missing_assets: HashSet<String> = HashSet::new();
    let mut cursor_locked = false;
    let mut cam = [0.0f32, 1.7, 0.0, 0.0, 0.0];
    let asset_root = roots.asset_root();
    let check_asset = |p: &str, missing: &mut HashSet<String>| {
        if !asset_root.join(p).exists() {
            missing.insert(p.to_string());
        }
    };
    for e in &manifest.entities {
        positions.insert(e.name.clone(), e.position);
        alive.insert(e.name.clone());
        if let Some(g) = &e.glb_path {
            check_asset(g, &mut missing_assets);
        }
    }
    let dt = 1.0 / 60.0;
    // Approximate hit boxes so cf.raycast works in the smoke test (there are no real meshes headless).
    let mut shapes: HashMap<String, SmokeShape> = HashMap::new();
    let mut hb_dirty = true;
    let mut hb_cache: std::sync::Arc<Vec<lua_runtime::HitBox>> = std::sync::Arc::new(Vec::new());
    for f in 0..frames {
        for rt in &mut runtimes {
            if hb_dirty {
                hb_cache = std::sync::Arc::new(smoke_hitboxes(&shapes, &positions));
                hb_dirty = false;
            }
            if let Ok(mut g) = rt.shared.lock() {
                g.hitboxes = std::sync::Arc::clone(&hb_cache);
                g.pressed_keys = presses.iter().filter(|p| f >= p.from && f <= p.to).map(|p| p.key.clone()).collect();
                g.just_pressed_keys = presses.iter().filter(|p| f == p.from).map(|p| p.key.clone()).collect();
                g.just_released_keys = presses.iter().filter(|p| f == p.to + 1).map(|p| p.key.clone()).collect();
                g.ui_clicked = clicks.iter().filter(|c| c.1 == f).map(|c| c.0.clone()).collect();
                let md = mouse.iter().filter(|m| f >= m.1 && f <= m.2).fold((0.0f32, 0.0f32), |acc, m| (acc.0 + (m.0).0, acc.1 + (m.0).1));
                g.mouse_delta = [md.0, md.1];
                g.entity_positions = positions.clone();
                g.bounds = bounds.clone();
                g.cursor_locked = cursor_locked;
                g.screen = [1280.0, 720.0];
                g.camera_pos = [cam[0], cam[1], cam[2]];
                let (yaw, pitch) = (cam[3], cam[4]);
                g.camera_forward = [-yaw.sin() * pitch.cos(), pitch.sin(), -yaw.cos() * pitch.cos()];
            }
            let cmds = rt.tick(dt);
            for c in cmds {
                *counts.entry(c.kind_name()).or_default() += 1;
                match c {
                    LuaCommand::Log(m) => {
                        if logs.len() < 60 {
                            logs.push(m);
                        }
                    }
                    LuaCommand::Spawn { name, opts } => {
                        positions.insert(name.clone(), opts.pos);
                        if let Some(s) = SmokeShape::from_opts(&opts) {
                            shapes.insert(name.clone(), s);
                            hb_dirty = true;
                        }
                        if let Some(m) = &opts.model {
                            check_asset(m, &mut missing_assets);
                            let s = opts.fit_height.map(|h| [h * 0.5, h, h * 0.5]).or(opts.fit_max.map(|m| [m, m, m])).or(opts.fit_length.map(|l| [l * 0.2, l * 0.3, l])).unwrap_or([1.0, 1.0, 1.0]);
                            bounds.insert(name.clone(), s);
                        }
                        for t in [&opts.texture, &opts.normal_map, &opts.ao_map].into_iter().flatten() {
                            check_asset(t, &mut missing_assets);
                        }
                        if opts.particle.is_none() {
                            alive.insert(name);
                        }
                    }
                    LuaCommand::SpawnGlb { name, glb_path, pos, .. } => {
                        check_asset(&glb_path, &mut missing_assets);
                        positions.insert(name.clone(), pos);
                        alive.insert(name);
                    }
                    LuaCommand::SetPosition { entity, pos } => {
                        hb_dirty |= shapes.contains_key(&entity);
                        positions.insert(entity, pos);
                    }
                    LuaCommand::SetRotation { entity, rot } => {
                        if let Some(s) = shapes.get_mut(&entity) {
                            s.rot = rot;
                            hb_dirty = true;
                        }
                    }
                    LuaCommand::SetRotationY { entity, yaw } => {
                        if let Some(s) = shapes.get_mut(&entity) {
                            s.rot = [0.0, yaw, 0.0];
                            hb_dirty = true;
                        }
                    }
                    LuaCommand::SetScale { entity, scale } => {
                        if let Some(s) = shapes.get_mut(&entity) {
                            s.scale = scale;
                            hb_dirty = true;
                        }
                    }
                    LuaCommand::SetVisible { entity, visible } => {
                        if let Some(s) = shapes.get_mut(&entity) {
                            s.visible = visible;
                            hb_dirty = true;
                        }
                    }
                    LuaCommand::Despawn { entity } => {
                        alive.remove(&entity);
                        positions.remove(&entity);
                        hb_dirty |= shapes.remove(&entity).is_some();
                    }
                    LuaCommand::PlaySound { wav_path, .. } | LuaCommand::PlayLoop { wav_path, .. } => check_asset(&wav_path, &mut missing_assets),
                    LuaCommand::SetSkybox { path: Some(p), .. } => check_asset(&p, &mut missing_assets),
                    LuaCommand::Ui { id, opts } => {
                        let e = ui.entry(id).or_insert((String::new(), true));
                        if let Some(t) = &opts.text {
                            e.0 = t.clone();
                        }
                        if let Some(v) = opts.visible {
                            e.1 = v;
                        }
                        if let Some(img) = &opts.image {
                            check_asset(img, &mut missing_assets);
                        }
                    }
                    LuaCommand::UiRemove { id } => {
                        ui.remove(&id);
                    }
                    LuaCommand::SetCursorLocked(l) => cursor_locked = l,
                    LuaCommand::SetCamera { pos, yaw, pitch, .. } => cam = [pos[0], pos[1], pos[2], yaw, pitch],
                    _ => {}
                }
            }
            for e in rt.take_errors() {
                if !errors.contains(&e) && errors.len() < 25 {
                    errors.push(format!("frame {}: {}", f, e));
                }
            }
        }
    }
    let mut visible_ui: Vec<(String, String)> = ui.into_iter().filter(|(_, (t, v))| *v && !t.is_empty()).map(|(k, (t, _))| (k, t)).collect();
    visible_ui.sort();
    let mut missing: Vec<String> = missing_assets.into_iter().collect();
    missing.sort();
    let report = serde_json::json!({
        "ok": errors.is_empty() && missing.is_empty(),
        "frames": frames,
        "errors": errors,
        "missing_assets": missing,
        "asset_root": asset_root.to_string_lossy(),
        "commands": counts,
        "entities_alive": alive.len(),
        "camera": cam,
        "cursor_locked": cursor_locked,
        "visible_ui_text": visible_ui.into_iter().map(|(k, t)| format!("{}: {}", k, t)).collect::<Vec<_>>(),
        "logs": logs,
    });
    println!("{}", report);
    if !report["ok"].as_bool().unwrap_or(false) {
        std::process::exit(1);
    }
}

fn run_headless_verification(manifest: SceneManifest, roots: &Roots) {
    let wgsl_path = roots.resolve("assets/shaders/energy_shield.wgsl");
    let wgsl_entry_points = std::fs::read_to_string(&wgsl_path).map_err(|e| e.to_string()).and_then(|s| validate_wgsl_source(&s)).unwrap_or(0);

    let mut runtimes = init_lua_runtimes(&manifest, roots);
    let mut lua_commands = 0usize;
    let (mut lua_impulses, mut lua_rotations) = (0usize, 0usize);
    let mut lua_errors: Vec<String> = Vec::new();
    for rt in &mut runtimes {
        if let Ok(mut g) = rt.shared.lock() {
            g.pressed_keys.insert("Space".to_string());
        }
        for _ in 0..30 {
            let cmds = rt.tick(1.0 / 60.0);
            lua_commands += cmds.len();
            for c in &cmds {
                match c.kind_name() {
                    "apply_impulse" | "set_velocity" | "apply_torque_impulse" | "set_angular_velocity" => lua_impulses += 1,
                    "set_rotation" | "set_rotation_y" | "set_transform" => lua_rotations += 1,
                    _ => {}
                }
            }
        }
        lua_errors.extend(rt.take_errors());
    }

    let mut app = App::new();
    app.add_plugins((MinimalPlugins, TransformPlugin, AssetPlugin::default())).init_asset::<Mesh>().add_plugins(RapierPhysicsPlugin::<NoUserData>::default());
    let crate_ent = app.world_mut().spawn((Transform::from_xyz(0.0, 4.0, -4.0), RigidBody::Dynamic, Collider::cuboid(0.6, 0.6, 0.6), ExternalImpulse::default())).id();
    app.world_mut().spawn((Transform::from_xyz(0.0, -0.5, 0.0), RigidBody::Fixed, Collider::cuboid(18.0, 0.5, 18.0)));
    let y_start = app.world().get::<Transform>(crate_ent).unwrap().translation.y;
    for _ in 0..20 {
        app.update();
        std::thread::sleep(std::time::Duration::from_millis(8));
    }
    let y_end = app.world().get::<Transform>(crate_ent).unwrap().translation.y;

    let report = serde_json::json!({
        "ok": y_end < y_start && lua_errors.is_empty() && (manifest.lua_scripts.is_empty() || !runtimes.is_empty()),
        "scene": manifest.name,
        "entities_in_scene": manifest.entities.len(),
        "wgsl_entry_points": wgsl_entry_points,
        "lua_scripts_loaded": runtimes.len(),
        "lua_commands": lua_commands,
        "lua_impulses": lua_impulses,
        "lua_rotations": lua_rotations,
        "lua_errors": lua_errors,
        "rapier_y_start": y_start,
        "rapier_y_end": y_end,
    });
    println!("{}", report);
    if !report["ok"].as_bool().unwrap_or(false) {
        std::process::exit(1);
    }
}

/// F3: frame-rate overlay (FPS, frame time, entity count) for checking performance while playing.
#[derive(Component)]
struct FpsOverlay;

fn fps_overlay(
    mut commands: Commands,
    keys: Res<ButtonInput<KeyCode>>,
    diags: Res<bevy::diagnostic::DiagnosticsStore>,
    mut q: Query<(Entity, &mut Text), With<FpsOverlay>>,
    entities: Query<(), With<Transform>>,
    time: Res<Time<bevy::time::Real>>,
    mut acc: Local<f32>,
) {
    if keys.just_pressed(KeyCode::F3) {
        if let Some((e, _)) = q.iter().next() {
            commands.entity(e).despawn();
        } else {
            commands.spawn((
                FpsOverlay,
                Text::new("FPS ..."),
                Node { position_type: PositionType::Absolute, top: Val::Px(8.0), right: Val::Px(10.0), ..default() },
                TextFont { font_size: FontSize::Px(15.0), ..default() },
                TextColor(Color::srgb(0.5, 1.0, 0.6)),
                BackgroundColor(Color::srgba(0.0, 0.0, 0.0, 0.55)),
                GlobalZIndex(1000),
            ));
        }
        return;
    }
    *acc += time.delta_secs();
    if *acc < 0.25 {
        return;
    }
    *acc = 0.0;
    let fps = diags.get(&bevy::diagnostic::FrameTimeDiagnosticsPlugin::FPS).and_then(|d| d.smoothed()).unwrap_or(0.0);
    let ms = diags.get(&bevy::diagnostic::FrameTimeDiagnosticsPlugin::FRAME_TIME).and_then(|d| d.smoothed()).unwrap_or(0.0);
    for (_, mut t) in &mut q {
        t.0 = format!(" {:.0} FPS  {:.1} ms  {} objects  (F3) ", fps, ms, entities.iter().count());
    }
}

#[derive(Resource, Default)]
struct BenchFps {
    duration_secs: Option<f32>,
    warmup_frames: u32,
    elapsed: f32,
    frame_ms: Vec<f32>,
    /// Main-thread game-logic time per frame (First..Last schedules), independent of vsync / window throttling.
    cpu_ms: Vec<f32>,
    frame_start: Option<std::time::Instant>,
}

fn parse_bench_fps(args: &[String]) -> BenchFps {
    let duration_secs = args
        .iter()
        .position(|a| a == "--bench-fps")
        .and_then(|i| args.get(i + 1))
        .and_then(|s| s.parse::<f32>().ok())
        .filter(|v| *v > 0.0);
    BenchFps { duration_secs, warmup_frames: 15, elapsed: 0.0, frame_ms: Vec::new(), cpu_ms: Vec::new(), frame_start: None }
}

fn bench_frame_begin(mut bench: ResMut<BenchFps>) {
    if bench.duration_secs.is_some() {
        bench.frame_start = Some(std::time::Instant::now());
    }
}

fn bench_frame_end(mut bench: ResMut<BenchFps>) {
    if bench.duration_secs.is_some() && bench.warmup_frames == 0 {
        if let Some(t) = bench.frame_start.take() {
            let ms = t.elapsed().as_secs_f32() * 1000.0;
            bench.cpu_ms.push(ms);
        }
    }
}

fn bench_fps_tick(
    time: Res<Time>,
    mut bench: ResMut<BenchFps>,
    entities: Query<Entity>,
    sound_cache: Res<SoundCache>,
    audio_assets: Res<Assets<AudioSource>>,
    diags: Res<bevy::diagnostic::DiagnosticsStore>,
    mut exit: MessageWriter<AppExit>,
) {
    let Some(dur) = bench.duration_secs else { return };
    if bench.warmup_frames > 0 {
        bench.warmup_frames -= 1;
        return;
    }
    let dt = time.delta_secs();
    if dt > 0.0 {
        bench.elapsed += dt;
        bench.frame_ms.push(dt * 1000.0);
    }
    if bench.elapsed >= dur {
        let frames = bench.frame_ms.len();
        let avg_fps = if bench.elapsed > 0.0 { frames as f32 / bench.elapsed } else { 0.0 };
        let mut sorted = bench.frame_ms.clone();
        sorted.sort_by(|a, b| a.partial_cmp(b).unwrap_or(std::cmp::Ordering::Equal));
        let p99_ms = sorted.get((sorted.len() * 99 / 100).min(sorted.len().saturating_sub(1))).copied().unwrap_or(0.0);
        let max_ms = sorted.last().copied().unwrap_or(0.0);
        let min_fps = if max_ms > 0.0 { 1000.0 / max_ms } else { 0.0 };
        // Per render pass GPU / render-thread time (ms), biggest first: shows what the frame spends its time on.
        let mut passes: Vec<(String, f64)> = diags
            .iter()
            .filter_map(|d| {
                let p = d.path().as_str().to_string();
                (p.ends_with("elapsed_gpu") || p.ends_with("elapsed_cpu")).then(|| (p, d.average().unwrap_or(0.0)))
            })
            .collect();
        passes.sort_by(|a, b| b.1.partial_cmp(&a.1).unwrap_or(std::cmp::Ordering::Equal));
        passes.truncate(14);
        let gpu_ms: f64 = diags.iter().filter(|d| { let p = d.path().as_str(); p.ends_with("elapsed_gpu") && p.matches('/').count() == 1 }).filter_map(|d| d.average()).sum();
        let cpu_avg = bench.cpu_ms.iter().sum::<f32>() / bench.cpu_ms.len().max(1) as f32;
        let audio_loaded = sound_cache.0.values().filter(|h| audio_assets.get(h.id()).is_some()).count();
        println!(
            "{}",
            serde_json::json!({
                "ok": true,
                "frames": frames,
                "elapsed_secs": bench.elapsed,
                "avg_fps": (avg_fps * 10.0).round() / 10.0,
                "min_fps": (min_fps * 10.0).round() / 10.0,
                "p99_ms": (p99_ms * 100.0).round() / 100.0,
                "cpu_ms_avg": (cpu_avg * 100.0).round() / 100.0,
                "cpu_fps_limit": if cpu_avg > 0.0 { (1000.0 / cpu_avg).round() } else { 0.0 },
                "gpu_ms": (gpu_ms * 100.0).round() / 100.0,
                "passes": passes.iter().map(|(p, v)| format!("{} {:.2}", p, v)).collect::<Vec<_>>(),
                "entities": entities.iter().count(),
                "audio_cached": sound_cache.0.len(),
                "audio_loaded": audio_loaded,
            })
        );
        bench.duration_secs = None;
        exit.write(AppExit::Success);
    }
}

#[allow(dead_code)]
fn _path_used(_: &Path) {}
