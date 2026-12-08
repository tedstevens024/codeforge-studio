// CodeForge Luau runtime: the `cf.*` scripting API.
//
// Scripts never touch the ECS directly. Calls that change the world push a LuaCommand that the
// engine applies at the end of the frame; calls that read the world (input, raycasts, bounds,
// UI clicks, animation names...) read a snapshot the engine fills in before on_update runs.
use mlua::{Lua, LuaSerdeExt, Table, Value};
use std::collections::{HashMap, HashSet};
use std::path::{Path, PathBuf};
use std::sync::{Arc, Mutex};
use std::time::SystemTime;

#[derive(Debug, Clone, Default)]
pub struct LightOpts {
    pub kind: String, // point | spot | directional
    pub color: [f32; 3],
    pub intensity: f32,
    pub range: f32,
    pub angle: f32,
    pub penumbra: f32,
    pub shadows: bool,
}

#[derive(Debug, Clone, Default)]
pub struct ParticleOpts {
    pub vel: [f32; 3],
    pub gravity: f32,
    pub life: f32,
    pub spin: [f32; 3],
    pub floor: Option<f32>,
    pub bounce: f32,
    pub shrink: bool,
    pub fade: bool,
    pub drag: f32,
}

#[derive(Debug, Clone)]
pub struct SpawnOpts {
    pub kind: String,
    pub model: Option<String>,
    pub pos: [f32; 3],
    pub rot: [f32; 3],
    pub scale: [f32; 3],
    pub size: [f32; 3],
    pub radius: f32,
    pub radius_top: Option<f32>,
    pub height: f32,
    pub inner: f32,
    pub color: [f32; 4],
    pub emissive: Option<[f32; 3]>,
    pub emissive_strength: f32,
    pub unlit: bool,
    pub opacity: f32,
    pub additive: bool,
    pub double_sided: bool,
    pub roughness: f32,
    pub metallic: f32,
    pub texture: Option<String>,
    pub normal_map: Option<String>,
    pub ao_map: Option<String>,
    pub uv_repeat: [f32; 2],
    pub fit_height: Option<f32>,
    pub fit_max: Option<f32>,
    pub fit_length: Option<f32>,
    pub ground: bool,
    /// which axes to centre the fitted model on: x, y, z (true = x and z)
    pub center: [bool; 3],
    pub parent: Option<String>,
    pub visible: bool,
    pub hit: bool,
    pub light: Option<LightOpts>,
    pub particle: Option<ParticleOpts>,
    pub fog: bool,
    pub physics: String,
    pub mass: f32,
    pub restitution: f32,
    pub friction: f32,
    pub gravity_scale: f32,
    pub is_sensor: bool,
    pub anim: Option<String>,
    pub anim_loop: bool,
    pub anim_speed: f32,
    pub cast_shadows: bool,
    pub shader: Option<String>,
    /// Hide the object (and its children) when the camera is farther than this (metres). LOD / draw distance.
    pub cull_distance: Option<f32>,
    /// Levels of detail: (model path, distance it starts at), nearest first.
    pub lods: Vec<(String, f32)>,
}

impl Default for SpawnOpts {
    fn default() -> Self {
        Self {
            kind: "box".into(),
            model: None,
            pos: [0.0; 3],
            rot: [0.0; 3],
            scale: [1.0; 3],
            size: [1.0; 3],
            radius: 0.5,
            radius_top: None,
            height: 1.0,
            inner: 0.0,
            color: [1.0, 1.0, 1.0, 1.0],
            emissive: None,
            emissive_strength: 1.0,
            unlit: false,
            opacity: 1.0,
            additive: false,
            double_sided: false,
            roughness: 0.8,
            metallic: 0.0,
            texture: None,
            normal_map: None,
            ao_map: None,
            uv_repeat: [1.0, 1.0],
            fit_height: None,
            fit_max: None,
            fit_length: None,
            ground: false,
            center: [false; 3],
            parent: None,
            visible: true,
            hit: true,
            light: None,
            particle: None,
            fog: true,
            physics: "none".into(),
            mass: 10.0,
            restitution: 0.3,
            friction: 0.6,
            gravity_scale: 1.0,
            is_sensor: false,
            anim: None,
            anim_loop: true,
            anim_speed: 1.0,
            cast_shadows: true,
            shader: None,
            cull_distance: None,
            lods: Vec::new(),
        }
    }
}

#[derive(Debug, Clone, Copy)]
pub enum UiVal {
    Px(f32),
    Pct(f32),
}

/// Every field is optional: on create, missing fields use defaults; on update only the given
/// fields change. That lets a script call cf.ui_text("score", {text = "..."}) every frame.
#[derive(Debug, Clone, Default)]
pub struct UiOpts {
    pub kind: String,
    pub left: Option<UiVal>,
    pub top: Option<UiVal>,
    pub right: Option<UiVal>,
    pub bottom: Option<UiVal>,
    pub width: Option<UiVal>,
    pub height: Option<UiVal>,
    pub translate: Option<[f32; 2]>,
    pub rotate: Option<f32>,
    pub scale: Option<f32>,
    pub bg: Option<[f32; 4]>,
    pub color: Option<[f32; 4]>,
    pub text: Option<String>,
    pub font_size: Option<f32>,
    pub align: Option<String>,
    pub border_width: Option<f32>,
    pub border_color: Option<[f32; 4]>,
    pub radius: Option<f32>,
    pub opacity: Option<f32>,
    pub z: Option<i32>,
    pub visible: Option<bool>,
    pub image: Option<String>,
    pub parent: Option<String>,
    pub padding: Option<f32>,
}

#[derive(Debug, Clone, Default)]
pub struct RainOpts {
    pub count: usize,
    pub area: f32,
    pub height: f32,
    pub speed: f32,
    pub length: f32,
    pub color: [f32; 4],
}

#[derive(Debug, Clone)]
pub enum LuaCommand {
    Log(String),
    SetHud(String),
    SetPosition { entity: String, pos: [f32; 3] },
    SetRotationY { entity: String, yaw: f32 },
    SetRotation { entity: String, rot: [f32; 3] },
    SetScale { entity: String, scale: [f32; 3] },
    SetVisible { entity: String, visible: bool },
    SetColor { entity: String, color: [f32; 4] },
    SetEmissive { entity: String, color: [f32; 3], strength: f32 },
    SetOpacity { entity: String, opacity: f32 },
    SetLight { entity: String, intensity: Option<f32>, color: Option<[f32; 3]>, range: Option<f32> },
    SetLine { entity: String, a: [f32; 3], b: [f32; 3], thickness: f32 },
    ApplyImpulse { entity: String, impulse: [f32; 3] },
    ApplyTorqueImpulse { entity: String, torque: [f32; 3] },
    SetAngularVelocity { entity: String, velocity: [f32; 3] },
    SetVelocity { entity: String, velocity: [f32; 3] },
    SpawnGlb { name: String, glb_path: String, pos: [f32; 3], scale: f32, physics: String },
    Spawn { name: String, opts: Box<SpawnOpts> },
    Despawn { entity: String },
    PlayAnim { entity: String, clip: String, looped: bool, speed: f32, fade: f32, restart: bool, layer: Option<String>, weight: f32 },
    BlendAnim { entity: String, weights: Vec<(String, f32)>, speed: f32 },
    SpawnController { name: String, pos: [f32; 3], opts: Box<crate::controller::ControllerOpts> },
    ControllerSet { name: String, opts: Box<crate::controller::ControllerOpts> },
    ControllerInput { name: String, mv: [f32; 2], jump: bool, sprint: bool },
    StopAnim { entity: String, layer: Option<String>, fade: f32 },
    SetNodeRotation { entity: String, node: String, rot: [f32; 3] },
    TrackNode { entity: String, node: String },
    SetCamera { pos: [f32; 3], yaw: f32, pitch: f32, roll: f32 },
    SetFov { degrees: f32 },
    SetCursorLocked(bool),
    Ui { id: String, opts: Box<UiOpts> },
    UiRemove { id: String },
    PlaySound { wav_path: String, volume: f32, speed: f32, bus: Option<String> },
    PlayLoop { id: String, wav_path: String, volume: f32, speed: f32, bus: Option<String> },
    SetBusVolume { bus: String, volume: f32 },
    StopSound { id: String },
    SetSoundVolume { id: String, volume: f32 },
    SetFog { color: [f32; 3], density: f32 },
    SetSkyColor([f32; 3]),
    SetAmbient { color: [f32; 3], brightness: f32 },
    SetExposure(f32),
    SetBloom(f32),
    SetGraphics(crate::scene::GraphicsSettings),
    SetSkybox { path: Option<String>, brightness: f32 },
    SetRain(Option<RainOpts>),
    SetWeaponModel { glb_path: String },
    WeaponKick { amount: f32 },
    Quit,
}

impl LuaCommand {
    pub fn kind_name(&self) -> &'static str {
        match self {
            LuaCommand::Log(_) => "log",
            LuaCommand::SetHud(_) => "set_hud",
            LuaCommand::SetPosition { .. } => "set_position",
            LuaCommand::SetRotationY { .. } => "set_rotation_y",
            LuaCommand::SetRotation { .. } => "set_rotation",
            LuaCommand::SetScale { .. } => "set_scale",
            LuaCommand::SetVisible { .. } => "set_visible",
            LuaCommand::SetColor { .. } => "set_color",
            LuaCommand::SetEmissive { .. } => "set_emissive",
            LuaCommand::SetOpacity { .. } => "set_opacity",
            LuaCommand::SetLight { .. } => "set_light",
            LuaCommand::SetLine { .. } => "set_line",
            LuaCommand::ApplyImpulse { .. } => "apply_impulse",
            LuaCommand::ApplyTorqueImpulse { .. } => "apply_torque_impulse",
            LuaCommand::SetAngularVelocity { .. } => "set_angular_velocity",
            LuaCommand::SetVelocity { .. } => "set_velocity",
            LuaCommand::SpawnGlb { .. } => "spawn_glb",
            LuaCommand::Spawn { .. } => "spawn",
            LuaCommand::Despawn { .. } => "despawn",
            LuaCommand::PlayAnim { .. } => "play_anim",
            LuaCommand::BlendAnim { .. } => "blend_anim",
            LuaCommand::SpawnController { .. } => "spawn_controller",
            LuaCommand::ControllerSet { .. } => "controller_set",
            LuaCommand::ControllerInput { .. } => "controller_input",
            LuaCommand::StopAnim { .. } => "stop_anim",
            LuaCommand::SetNodeRotation { .. } => "set_node_rotation",
            LuaCommand::TrackNode { .. } => "track_node",
            LuaCommand::SetCamera { .. } => "set_camera",
            LuaCommand::SetFov { .. } => "set_fov",
            LuaCommand::SetCursorLocked(_) => "set_cursor_locked",
            LuaCommand::Ui { .. } => "ui",
            LuaCommand::UiRemove { .. } => "ui_remove",
            LuaCommand::PlaySound { .. } => "play_sound",
            LuaCommand::PlayLoop { .. } => "play_loop",
            LuaCommand::SetBusVolume { .. } => "set_volume",
            LuaCommand::StopSound { .. } => "stop_sound",
            LuaCommand::SetSoundVolume { .. } => "set_sound_volume",
            LuaCommand::SetFog { .. } => "set_fog",
            LuaCommand::SetSkyColor(_) => "set_sky_color",
            LuaCommand::SetAmbient { .. } => "set_ambient",
            LuaCommand::SetExposure(_) => "set_exposure",
            LuaCommand::SetBloom(_) => "set_bloom",
            LuaCommand::SetGraphics(_) => "set_graphics",
            LuaCommand::SetSkybox { .. } => "set_skybox",
            LuaCommand::SetRain(_) => "set_rain",
            LuaCommand::SetWeaponModel { .. } => "set_weapon_model",
            LuaCommand::WeaponKick { .. } => "weapon_kick",
            LuaCommand::Quit => "quit",
        }
    }
}

/// One oriented box per visible mesh under a hittable entity, for cf.raycast.
#[derive(Debug, Clone)]
pub struct HitBox {
    pub root: String,
    pub part: String,
    pub center: [f32; 3],
    pub axes: [[f32; 3]; 3],
    pub half: [f32; 3],
}

#[derive(Default)]
pub struct LuaSharedState {
    pub commands: Vec<LuaCommand>,
    pub pressed_keys: HashSet<String>,
    pub just_pressed_keys: HashSet<String>,
    pub just_released_keys: HashSet<String>,
    pub entity_positions: HashMap<String, [f32; 3]>,
    pub camera_pos: [f32; 3],
    pub camera_forward: [f32; 3],
    pub crosshair_hit: Option<(String, f32, [f32; 3])>,
    pub elapsed_secs: f64,
    pub mouse_delta: [f32; 2],
    /// First gamepad: left x/y, right x/y, left trigger, right trigger (y up = +1). None = no pad.
    pub gamepad: Option<[f32; 6]>,
    pub mouse_wheel: f32,
    pub cursor_locked: bool,
    pub screen: [f32; 2],
    pub ui_clicked: HashSet<String>,
    pub ui_hovered: HashSet<String>,
    pub bounds: HashMap<String, [f32; 3]>,
    pub node_positions: HashMap<String, [f32; 3]>,
    pub anim_names: HashMap<String, Vec<String>>,
    pub anim_finished: HashSet<String>,
    pub hitboxes: Arc<Vec<HitBox>>,
    pub errors: Vec<String>,
    pub auto_name: u64,
    /// Volume buses (master, music, sfx); a missing bus is 1.0.
    pub bus_volumes: HashMap<String, f32>,
    /// cf.controller_state snapshots, by controller name.
    pub controllers: HashMap<String, crate::controller::ControllerInfo>,
}

pub struct LuaRuntime {
    lua: Lua,
    script_path: PathBuf,
    last_modified: Option<SystemTime>,
    std_modules: HashSet<String>,
    pub shared: Arc<Mutex<LuaSharedState>>,
}

// ---------- table parsing helpers (errors become Lua errors with a clear message) ----------

fn num(v: &Value) -> Option<f32> {
    match v {
        Value::Integer(i) => Some(*i as f32),
        Value::Number(n) => Some(*n as f32),
        Value::String(s) => s.to_string_lossy().trim().parse::<f32>().ok(),
        _ => None,
    }
}

fn get_f(t: &Table, k: &str, d: f32) -> f32 {
    t.get::<Value>(k).ok().and_then(|v| num(&v)).unwrap_or(d)
}

fn get_opt_f(t: &Table, k: &str) -> Option<f32> {
    t.get::<Value>(k).ok().and_then(|v| num(&v))
}

fn get_b(t: &Table, k: &str, d: bool) -> bool {
    match t.get::<Value>(k) {
        Ok(Value::Boolean(b)) => b,
        Ok(Value::Nil) | Err(_) => d,
        Ok(v) => num(&v).map(|n| n != 0.0).unwrap_or(d),
    }
}

fn get_s(t: &Table, k: &str) -> Option<String> {
    match t.get::<Value>(k) {
        Ok(Value::String(s)) => Some(s.to_string_lossy().to_string()),
        _ => None,
    }
}

/// {x=,y=,z=} or {1,2,3} or a single number (splat).
fn vec3_of(v: &Value) -> Option<[f32; 3]> {
    match v {
        Value::Table(t) => {
            let a = t.get::<Value>("x").ok().and_then(|v| num(&v)).or_else(|| t.get::<Value>(1).ok().and_then(|v| num(&v)));
            let b = t.get::<Value>("y").ok().and_then(|v| num(&v)).or_else(|| t.get::<Value>(2).ok().and_then(|v| num(&v)));
            let c = t.get::<Value>("z").ok().and_then(|v| num(&v)).or_else(|| t.get::<Value>(3).ok().and_then(|v| num(&v)));
            match (a, b, c) {
                (Some(a), Some(b), Some(c)) => Some([a, b, c]),
                (Some(a), Some(b), None) => Some([a, b, 0.0]),
                _ => None,
            }
        }
        other => num(other).map(|n| [n, n, n]),
    }
}

fn get_v3(t: &Table, k: &str) -> Option<[f32; 3]> {
    t.get::<Value>(k).ok().and_then(|v| vec3_of(&v))
}

/// 0xRRGGBB, "#rrggbb", {r,g,b[,a]} or {1,0.5,0.2[,a]} (0..1). Colours are sRGB like three.js hex.
pub fn color_of(v: &Value) -> Option<[f32; 4]> {
    let hex = |h: u32| {
        [((h >> 16) & 255) as f32 / 255.0, ((h >> 8) & 255) as f32 / 255.0, (h & 255) as f32 / 255.0, 1.0]
    };
    match v {
        Value::Integer(i) => Some(hex(*i as u32)),
        Value::Number(n) => Some(hex(*n as u32)),
        Value::String(s) => {
            let st = s.to_string_lossy();
            let st = st.trim().trim_start_matches('#').trim_start_matches("0x");
            if st.len() == 8 {
                u32::from_str_radix(st, 16).ok().map(|h| [
                    ((h >> 24) & 255) as f32 / 255.0,
                    ((h >> 16) & 255) as f32 / 255.0,
                    ((h >> 8) & 255) as f32 / 255.0,
                    (h & 255) as f32 / 255.0,
                ])
            } else {
                u32::from_str_radix(st, 16).ok().map(hex)
            }
        }
        Value::Table(t) => {
            let g = |k: &str, i: i64| t.get::<Value>(k).ok().and_then(|v| num(&v)).or_else(|| t.get::<Value>(i).ok().and_then(|v| num(&v)));
            Some([g("r", 1)?, g("g", 2)?, g("b", 3)?, g("a", 4).unwrap_or(1.0)])
        }
        _ => None,
    }
}

fn get_color(t: &Table, k: &str) -> Option<[f32; 4]> {
    t.get::<Value>(k).ok().and_then(|v| color_of(&v))
}

fn ui_val(v: &Value) -> Option<UiVal> {
    match v {
        Value::String(s) => {
            let st = s.to_string_lossy();
            let st = st.trim();
            if let Some(p) = st.strip_suffix('%') {
                p.trim().parse::<f32>().ok().map(UiVal::Pct)
            } else {
                st.trim_end_matches("px").trim().parse::<f32>().ok().map(UiVal::Px)
            }
        }
        other => num(other).map(UiVal::Px),
    }
}

fn get_ui_val(t: &Table, k: &str) -> Option<UiVal> {
    t.get::<Value>(k).ok().and_then(|v| ui_val(&v))
}

pub fn parse_spawn_opts(t: &Table) -> mlua::Result<SpawnOpts> {
    let mut o = SpawnOpts::default();
    o.model = get_s(t, "model");
    let kind = get_s(t, "kind").unwrap_or_else(|| {
        if o.model.is_some() {
            "model".into()
        } else if t.contains_key("light").unwrap_or(false) {
            "light".into()
        } else {
            "box".into()
        }
    });
    o.kind = kind.to_lowercase();
    if o.kind == "glb" {
        o.kind = "model".into();
    }
    if o.kind == "model" && o.model.is_none() {
        return Err(mlua::Error::runtime("cf.spawn: kind 'model' needs model = \"models/<file>.glb\""));
    }
    o.pos = get_v3(t, "pos").unwrap_or([get_f(t, "x", 0.0), get_f(t, "y", 0.0), get_f(t, "z", 0.0)]);
    o.rot = get_v3(t, "rot").unwrap_or([get_f(t, "rx", 0.0), get_f(t, "ry", 0.0), get_f(t, "rz", 0.0)]);
    o.scale = get_v3(t, "scale").unwrap_or([1.0; 3]);
    if let Some(sz) = get_v3(t, "size") {
        o.size = sz;
    } else {
        o.size = [get_f(t, "w", 1.0), get_f(t, "h", 1.0), get_f(t, "d", 1.0)];
    }
    o.radius = get_f(t, "radius", 0.5);
    o.radius_top = get_opt_f(t, "radius_top");
    o.height = get_f(t, "height", if t.contains_key("h").unwrap_or(false) { get_f(t, "h", 1.0) } else { 1.0 });
    o.inner = get_f(t, "inner", 0.0);
    o.color = get_color(t, "color").unwrap_or([1.0, 1.0, 1.0, 1.0]);
    o.emissive = get_color(t, "emissive").map(|c| [c[0], c[1], c[2]]);
    o.emissive_strength = get_f(t, "emissive_strength", 1.0);
    o.unlit = get_b(t, "unlit", false);
    o.opacity = get_f(t, "opacity", 1.0);
    o.additive = get_b(t, "additive", false);
    o.double_sided = get_b(t, "double_sided", false);
    o.roughness = get_f(t, "roughness", 0.8);
    o.metallic = get_f(t, "metallic", get_f(t, "metalness", 0.0));
    o.texture = get_s(t, "texture");
    o.normal_map = get_s(t, "normal_map");
    o.ao_map = get_s(t, "ao_map");
    if let Some(r) = get_v3(t, "uv_repeat") {
        o.uv_repeat = [r[0], r[1]];
    }
    o.fit_height = get_opt_f(t, "fit_height");
    o.fit_max = get_opt_f(t, "fit_max");
    o.fit_length = get_opt_f(t, "fit_length");
    o.ground = get_b(t, "ground", false);
    o.center = match t.get::<Value>("center") {
        Ok(Value::Boolean(true)) => [true, false, true],
        Ok(Value::String(a)) => {
            let a = a.to_string_lossy().to_lowercase();
            [a.contains('x'), a.contains('y'), a.contains('z')]
        }
        _ => [false; 3],
    };
    o.parent = get_s(t, "parent");
    o.visible = get_b(t, "visible", true);
    let in_camera = o.parent.as_deref() == Some("camera");
    o.hit = get_b(t, "hit", !in_camera);
    o.fog = get_b(t, "fog", true);
    o.physics = get_s(t, "physics").unwrap_or_else(|| "none".into());
    o.mass = get_f(t, "mass", 10.0);
    o.restitution = get_f(t, "restitution", 0.3);
    o.friction = get_f(t, "friction", 0.6);
    o.gravity_scale = get_f(t, "gravity_scale", 1.0);
    o.is_sensor = get_b(t, "sensor", false);
    o.anim = get_s(t, "anim");
    o.anim_loop = get_b(t, "anim_loop", true);
    o.anim_speed = get_f(t, "anim_speed", 1.0);
    o.cast_shadows = get_b(t, "shadows", true);
    o.cull_distance = get_opt_f(t, "cull_distance").filter(|d| *d > 0.0);
    // lods = {{model = "models/x_lod1.glb", dist = 25}, {"models/x_lod2.glb", 60}}
    if let Ok(Value::Table(lt)) = t.get::<Value>("lods") {
        for v in lt.sequence_values::<Value>() {
            if let Ok(Value::Table(e)) = v {
                let m = get_s(&e, "model").or_else(|| e.get::<String>(1).ok());
                let d = get_opt_f(&e, "dist").or_else(|| e.get::<f32>(2).ok());
                match (m, d) {
                    (Some(m), Some(d)) if d > 0.0 => o.lods.push((m, d)),
                    _ => return Err(mlua::Error::runtime("spawn: each lods entry is {model = \"models/x_lod1.glb\", dist = 25}")),
                }
            }
        }
        o.lods.sort_by(|a, b| a.1.total_cmp(&b.1));
    }
    o.shader = get_s(t, "shader");
    if let Ok(Value::Table(l)) = t.get::<Value>("light") {
        o.kind = "light".into();
        let kind = get_s(&l, "kind").unwrap_or_else(|| "point".into());
        let c = get_color(&l, "color").unwrap_or([1.0; 4]);
        o.light = Some(LightOpts {
            // Shadows are opt-in for script lights (three.js castShadow = false): each shadowed light re-renders the scene.
            shadows: get_b(&l, "shadows", false),
            kind,
            color: [c[0], c[1], c[2]],
            intensity: get_f(&l, "intensity", 10.0),
            range: get_f(&l, "range", 16.0),
            angle: get_f(&l, "angle", 0.6),
            penumbra: get_f(&l, "penumbra", 0.2),
        });
    } else if let Ok(Value::String(s)) = t.get::<Value>("light") {
        let kind = s.to_string_lossy().to_string();
        o.kind = "light".into();
        o.light = Some(LightOpts {
            shadows: get_b(t, "shadows", false),
            kind,
            color: [o.color[0], o.color[1], o.color[2]],
            intensity: get_f(t, "intensity", 10.0),
            range: get_f(t, "range", 16.0),
            angle: get_f(t, "angle", 0.6),
            penumbra: get_f(t, "penumbra", 0.2),
        });
    }
    if let Ok(Value::Table(p)) = t.get::<Value>("particle") {
        o.particle = Some(ParticleOpts {
            vel: get_v3(&p, "vel").unwrap_or([0.0; 3]),
            gravity: get_f(&p, "gravity", 14.0),
            life: get_f(&p, "life", 0.6),
            spin: get_v3(&p, "spin").unwrap_or([0.0; 3]),
            floor: get_opt_f(&p, "floor"),
            bounce: get_f(&p, "bounce", 0.0),
            shrink: get_b(&p, "shrink", false),
            fade: get_b(&p, "fade", false),
            drag: get_f(&p, "drag", 0.0),
        });
        if !t.contains_key("hit").unwrap_or(false) {
            o.hit = false;
        }
        if !t.contains_key("shadows").unwrap_or(false) {
            o.cast_shadows = false;
        }
    }
    const KINDS: &[&str] = &["model", "box", "sphere", "cylinder", "cone", "plane", "circle", "ring", "capsule", "octahedron", "light", "empty", "line"];
    if !KINDS.contains(&o.kind.as_str()) {
        return Err(mlua::Error::runtime(format!("cf.spawn: unknown kind '{}' (use one of {:?})", o.kind, KINDS)));
    }
    Ok(o)
}

pub fn parse_ui_opts(kind: &str, t: &Table) -> UiOpts {
    UiOpts {
        kind: kind.to_string(),
        left: get_ui_val(t, "left").or_else(|| get_ui_val(t, "x")),
        top: get_ui_val(t, "top").or_else(|| get_ui_val(t, "y")),
        right: get_ui_val(t, "right"),
        bottom: get_ui_val(t, "bottom"),
        width: get_ui_val(t, "width").or_else(|| get_ui_val(t, "w")),
        height: get_ui_val(t, "height").or_else(|| get_ui_val(t, "h")),
        translate: get_v3(t, "translate").map(|v| [v[0], v[1]]).or_else(|| {
            if get_b(t, "center", false) {
                Some([-50.0, -50.0])
            } else if get_b(t, "center_x", false) {
                Some([-50.0, 0.0])
            } else {
                None
            }
        }),
        rotate: get_opt_f(t, "rotate"),
        scale: get_opt_f(t, "scale"),
        bg: get_color(t, "bg"),
        color: get_color(t, "color"),
        text: match t.get::<Value>("text") {
            Ok(Value::String(s)) => Some(s.to_string_lossy().to_string()),
            Ok(v) => num(&v).map(|n| if n.fract() == 0.0 { format!("{}", n as i64) } else { format!("{}", n) }),
            Err(_) => None,
        },
        font_size: get_opt_f(t, "font_size").or_else(|| get_opt_f(t, "size")),
        align: get_s(t, "align"),
        border_width: get_opt_f(t, "border_width").or_else(|| get_opt_f(t, "border")),
        border_color: get_color(t, "border_color"),
        radius: get_opt_f(t, "radius"),
        opacity: get_opt_f(t, "opacity"),
        z: get_opt_f(t, "z").map(|z| z as i32),
        visible: match t.get::<Value>("visible") {
            Ok(Value::Boolean(b)) => Some(b),
            _ => None,
        },
        image: get_s(t, "image"),
        parent: get_s(t, "parent"),
        padding: get_opt_f(t, "padding"),
    }
}

/// Ray vs oriented box (slab test). Returns distance along the ray.
fn ray_obb(o: [f32; 3], d: [f32; 3], b: &HitBox) -> Option<f32> {
    let p = [b.center[0] - o[0], b.center[1] - o[1], b.center[2] - o[2]];
    let mut tmin = f32::NEG_INFINITY;
    let mut tmax = f32::INFINITY;
    for i in 0..3 {
        let a = b.axes[i];
        let e = a[0] * p[0] + a[1] * p[1] + a[2] * p[2];
        let f = a[0] * d[0] + a[1] * d[1] + a[2] * d[2];
        let h = b.half[i].max(0.002);
        if f.abs() > 1e-7 {
            let mut t1 = (e + h) / f;
            let mut t2 = (e - h) / f;
            if t1 > t2 {
                std::mem::swap(&mut t1, &mut t2);
            }
            tmin = tmin.max(t1);
            tmax = tmax.min(t2);
            if tmin > tmax || tmax < 0.0 {
                return None;
            }
        } else if -e - h > 0.0 || -e + h < 0.0 {
            return None;
        }
    }
    Some(if tmin > 0.0 { tmin } else { tmax })
}

pub fn raycast_boxes(boxes: &[HitBox], o: [f32; 3], d: [f32; 3], max: f32, filter: &RayFilter) -> Vec<(String, f32, [f32; 3], String)> {
    let len = (d[0] * d[0] + d[1] * d[1] + d[2] * d[2]).sqrt().max(1e-6);
    let d = [d[0] / len, d[1] / len, d[2] / len];
    let mut hits: Vec<(String, f32, [f32; 3], String)> = Vec::new();
    for b in boxes {
        if !filter.accepts(&b.root) {
            continue;
        }
        if let Some(t) = ray_obb(o, d, b) {
            if t >= 0.0 && t <= max {
                hits.push((b.root.clone(), t, [o[0] + d[0] * t, o[1] + d[1] * t, o[2] + d[2] * t], b.part.clone()));
            }
        }
    }
    hits.sort_by(|a, b| a.1.partial_cmp(&b.1).unwrap_or(std::cmp::Ordering::Equal));
    hits
}

#[derive(Default)]
pub struct RayFilter {
    pub prefixes: Vec<String>,
    pub names: HashSet<String>,
    pub ignore: HashSet<String>,
    pub ignore_prefixes: Vec<String>,
}

impl RayFilter {
    fn accepts(&self, root: &str) -> bool {
        if self.ignore.contains(root) || self.ignore_prefixes.iter().any(|p| root.starts_with(p.as_str())) {
            return false;
        }
        if self.prefixes.is_empty() && self.names.is_empty() {
            return true;
        }
        self.names.contains(root) || self.prefixes.iter().any(|p| root.starts_with(p.as_str()))
    }

    /// nil = everything; "zombie_" = names starting with it; {"a","b"} = those names or prefixes;
    /// {only = {...}, ignore = {...}} for both.
    fn from_value(v: Option<Value>) -> Self {
        let mut f = RayFilter::default();
        let list = |v: Value, pre: &mut Vec<String>, names: &mut HashSet<String>| match v {
            Value::String(s) => pre.push(s.to_string_lossy().to_string()),
            Value::Table(t) => {
                for s in t.sequence_values::<String>().flatten() {
                    if s.ends_with('*') || s.ends_with('_') {
                        pre.push(s.trim_end_matches('*').to_string());
                    } else {
                        names.insert(s);
                    }
                }
            }
            _ => {}
        };
        match v {
            Some(Value::Table(t)) if t.contains_key("only").unwrap_or(false) || t.contains_key("ignore").unwrap_or(false) => {
                if let Ok(o) = t.get::<Value>("only") {
                    list(o, &mut f.prefixes, &mut f.names);
                }
                if let Ok(i) = t.get::<Value>("ignore") {
                    list(i, &mut f.ignore_prefixes, &mut f.ignore);
                }
            }
            Some(other) => list(other, &mut f.prefixes, &mut f.names),
            None => {}
        }
        f
    }
}

impl LuaRuntime {
    pub fn new(script_path: PathBuf, asset_root: PathBuf) -> Result<Self, String> {
        let lua = Lua::new();
        let shared = Arc::new(Mutex::new(LuaSharedState::default()));
        Self::install_api(&lua, Arc::clone(&shared))?;
        Self::install_json(&lua, asset_root)?;
        // `require "weapons"` / `require("./weapons")` loads scripts/weapons.lua (or .luau) next to the main script.
        Self::install_require(&lua, script_path.parent().map(Path::to_path_buf).unwrap_or_default())?;
        let std_modules = HashSet::new();
        let mut rt = Self { lua, script_path, last_modified: None, std_modules, shared };
        rt.load_script()?;
        Ok(rt)
    }

    /// Luau has no `package` library: CodeForge's own `require` finds modules next to the main script.
    /// Accepted names: "weapons", "weapons.lua", "./weapons", "ai.zombie" or "ai/zombie" (sub-folder).
    /// Each module runs once and its return value is cached until the next hot reload.
    fn install_require(lua: &Lua, dir: PathBuf) -> Result<(), String> {
        let cache = lua.create_table().map_err(|e| e.to_string())?;
        lua.set_named_registry_value(MODULE_CACHE, cache).map_err(|e| e.to_string())?;
        let req = lua
            .create_function(move |lua, name: String| {
                let mut key = name.trim().trim_start_matches("./").replace('\\', "/");
                for ext in [".luau", ".lua"] {
                    if let Some(k) = key.strip_suffix(ext) {
                        key = k.to_string();
                    }
                }
                if !key.contains('/') {
                    key = key.replace('.', "/");
                }
                let cache: Table = lua.named_registry_value(MODULE_CACHE)?;
                if let Ok(v) = cache.get::<Value>(key.as_str()) {
                    if !v.is_nil() {
                        return Ok(v);
                    }
                }
                let candidates = [format!("{key}.luau"), format!("{key}.lua"), format!("{key}/init.luau"), format!("{key}/init.lua")];
                let path = candidates.iter().map(|c| dir.join(c)).find(|p| p.is_file()).ok_or_else(|| {
                    mlua::Error::runtime(format!("module '{}' not found (looked for {} next to the main script)", name, candidates.join(", ")))
                })?;
                let code = std::fs::read_to_string(&path).map_err(|e| mlua::Error::runtime(format!("cannot read {}: {}", path.display(), e)))?;
                let chunk = format!("@{}", path.file_name().map(|f| f.to_string_lossy().to_string()).unwrap_or_default());
                let ret: Value = lua.load(&code).set_name(chunk).eval()?;
                let ret = if ret.is_nil() { Value::Boolean(true) } else { ret };
                cache.set(key.as_str(), ret.clone())?;
                Ok(ret)
            })
            .map_err(|e| e.to_string())?;
        lua.globals().set("require", req).map_err(|e| e.to_string())
    }

    fn install_api(lua: &Lua, shared: Arc<Mutex<LuaSharedState>>) -> Result<(), String> {
        let cf = lua.create_table().map_err(|e| e.to_string())?;
        let e2s = |e: mlua::Error| e.to_string();

        macro_rules! push_cmd {
            ($name:expr, $args:pat => $ty:ty, $body:expr) => {{
                let s = Arc::clone(&shared);
                let f = lua
                    .create_function(move |_, $args: $ty| {
                        if let Ok(mut g) = s.lock() {
                            g.commands.push($body);
                        }
                        Ok(())
                    })
                    .map_err(e2s)?;
                cf.set($name, f).map_err(e2s)?;
            }};
        }
        macro_rules! getter {
            ($name:expr, $args:pat => $ty:ty, |$g:ident| $body:expr) => {{
                let s = Arc::clone(&shared);
                let f = lua
                    .create_function(move |_lua, $args: $ty| {
                        let $g = s.lock().map_err(|_| mlua::Error::runtime("engine state poisoned"))?;
                        Ok($body)
                    })
                    .map_err(e2s)?;
                cf.set($name, f).map_err(e2s)?;
            }};
        }

        // ---- original API (kept for older scripts) ----
        push_cmd!("log", msg => String, LuaCommand::Log(msg));
        push_cmd!("set_hud", text => String, LuaCommand::SetHud(text));
        push_cmd!("set_position", (entity, x, y, z) => (String, f32, f32, f32), LuaCommand::SetPosition { entity, pos: [x, y, z] });
        push_cmd!("set_rotation_y", (entity, yaw) => (String, f32), LuaCommand::SetRotationY { entity, yaw });
        push_cmd!("apply_impulse", (entity, ix, iy, iz) => (String, f32, f32, f32), LuaCommand::ApplyImpulse { entity, impulse: [ix, iy, iz] });
        push_cmd!("apply_torque_impulse", (entity, ix, iy, iz) => (String, f32, f32, f32), LuaCommand::ApplyTorqueImpulse { entity, torque: [ix, iy, iz] });
        push_cmd!("set_angular_velocity", (entity, ix, iy, iz) => (String, f32, f32, f32), LuaCommand::SetAngularVelocity { entity, velocity: [ix, iy, iz] });
        push_cmd!("set_velocity", (entity, vx, vy, vz) => (String, f32, f32, f32), LuaCommand::SetVelocity { entity, velocity: [vx, vy, vz] });
        push_cmd!("spawn_glb", (name, glb_path, x, y, z, scale, physics) => (String, String, f32, f32, f32, Option<f32>, Option<String>),
            LuaCommand::SpawnGlb { name, glb_path, pos: [x, y, z], scale: scale.unwrap_or(1.0), physics: physics.unwrap_or_else(|| "none".into()) });
        push_cmd!("despawn", entity => String, LuaCommand::Despawn { entity });
        push_cmd!("set_weapon_model", glb_path => String, LuaCommand::SetWeaponModel { glb_path });
        push_cmd!("weapon_kick", amount => f32, LuaCommand::WeaponKick { amount });

        // ---- transforms & looks ----
        push_cmd!("set_rotation", (entity, rx, ry, rz) => (String, f32, f32, f32), LuaCommand::SetRotation { entity, rot: [rx, ry, rz] });
        {
            let s = Arc::clone(&shared);
            let f = lua
                .create_function(move |_, (entity, x, y, z, rx, ry, rz): (String, f32, f32, f32, Option<f32>, Option<f32>, Option<f32>)| {
                    if let Ok(mut g) = s.lock() {
                        g.commands.push(LuaCommand::SetPosition { entity: entity.clone(), pos: [x, y, z] });
                        if rx.is_some() || ry.is_some() || rz.is_some() {
                            g.commands.push(LuaCommand::SetRotation { entity, rot: [rx.unwrap_or(0.0), ry.unwrap_or(0.0), rz.unwrap_or(0.0)] });
                        }
                    }
                    Ok(())
                })
                .map_err(e2s)?;
            cf.set("set_transform", f).map_err(e2s)?;
        }
        push_cmd!("set_scale", (entity, sx, sy, sz) => (String, f32, Option<f32>, Option<f32>),
            LuaCommand::SetScale { entity, scale: [sx, sy.unwrap_or(sx), sz.unwrap_or(sy.unwrap_or(sx))] });
        push_cmd!("set_visible", (entity, v) => (String, bool), LuaCommand::SetVisible { entity, visible: v });
        {
            let s = Arc::clone(&shared);
            let f = lua
                .create_function(move |_, (entity, c, a): (String, Value, Option<f32>)| {
                    let mut col = color_of(&c).ok_or_else(|| mlua::Error::runtime("cf.set_color: colour must be 0xRRGGBB, \"#rrggbb\" or {r,g,b}"))?;
                    if let Some(a) = a {
                        col[3] = a;
                    }
                    s.lock().map(|mut g| g.commands.push(LuaCommand::SetColor { entity, color: col })).ok();
                    Ok(())
                })
                .map_err(e2s)?;
            cf.set("set_color", f).map_err(e2s)?;
        }
        {
            let s = Arc::clone(&shared);
            let f = lua
                .create_function(move |_, (entity, c, strength): (String, Value, Option<f32>)| {
                    let col = color_of(&c).unwrap_or([0.0; 4]);
                    s.lock().map(|mut g| g.commands.push(LuaCommand::SetEmissive { entity, color: [col[0], col[1], col[2]], strength: strength.unwrap_or(1.0) })).ok();
                    Ok(())
                })
                .map_err(e2s)?;
            cf.set("set_emissive", f).map_err(e2s)?;
        }
        push_cmd!("set_opacity", (entity, a) => (String, f32), LuaCommand::SetOpacity { entity, opacity: a });
        {
            let s = Arc::clone(&shared);
            let f = lua
                .create_function(move |_, (entity, intensity, c, range): (String, Option<f32>, Option<Value>, Option<f32>)| {
                    let color = c.and_then(|v| color_of(&v)).map(|c| [c[0], c[1], c[2]]);
                    s.lock().map(|mut g| g.commands.push(LuaCommand::SetLight { entity, intensity, color, range })).ok();
                    Ok(())
                })
                .map_err(e2s)?;
            cf.set("set_light", f).map_err(e2s)?;
        }
        push_cmd!("set_line", (entity, x1, y1, z1, x2, y2, z2, th) => (String, f32, f32, f32, f32, f32, f32, Option<f32>),
            LuaCommand::SetLine { entity, a: [x1, y1, z1], b: [x2, y2, z2], thickness: th.unwrap_or(0.01) });

        // ---- spawning ----
        {
            let s = Arc::clone(&shared);
            let f = lua
                .create_function(move |_, (name, opts): (Option<String>, Option<Table>)| {
                    let opts = match opts {
                        Some(t) => parse_spawn_opts(&t)?,
                        None => SpawnOpts::default(),
                    };
                    let mut g = s.lock().map_err(|_| mlua::Error::runtime("engine state poisoned"))?;
                    let name = match name {
                        Some(n) if !n.is_empty() => n,
                        _ => {
                            g.auto_name += 1;
                            format!("_auto_{}", g.auto_name)
                        }
                    };
                    g.commands.push(LuaCommand::Spawn { name: name.clone(), opts: Box::new(opts) });
                    Ok(name)
                })
                .map_err(e2s)?;
            cf.set("spawn", f).map_err(e2s)?;
        }

        // ---- animation ----
        {
            let s = Arc::clone(&shared);
            let f = lua
                .create_function(move |_, (entity, clip, o): (String, String, Option<Value>)| {
                    let (mut looped, mut speed, mut fade, mut restart, mut layer, mut weight) = (true, 1.0f32, 0.15f32, false, None, 1.0f32);
                    match o {
                        Some(Value::Table(t)) => {
                            looped = get_b(&t, "loop", true);
                            speed = get_f(&t, "speed", 1.0);
                            fade = get_f(&t, "fade", 0.15);
                            restart = get_b(&t, "restart", false);
                            weight = get_f(&t, "weight", 1.0).clamp(0.0, 1.0);
                            layer = get_s(&t, "layer").map(|l| l.to_lowercase());
                            if let Some(l) = &layer {
                                if l != "upper" {
                                    return Err(mlua::Error::runtime(format!("play_anim: layer '{}' must be \"upper\"", l)));
                                }
                            }
                        }
                        Some(Value::Boolean(b)) => looped = b,
                        _ => {}
                    }
                    s.lock().map(|mut g| g.commands.push(LuaCommand::PlayAnim { entity, clip, looped, speed, fade, restart, layer, weight })).ok();
                    Ok(())
                })
                .map_err(e2s)?;
            cf.set("play_anim", f).map_err(e2s)?;
        }
        push_cmd!("stop_anim", (entity, layer, fade) => (String, Option<String>, Option<f32>),
            LuaCommand::StopAnim { entity, layer, fade: fade.unwrap_or(0.2) });
        {
            // cf.blend_anim("hero", {walk = 0.3, run = 0.7}, {speed = 1}): several clips at once, weights normalised.
            let s = Arc::clone(&shared);
            let f = lua
                .create_function(move |_, (entity, w, o): (String, Table, Option<Table>)| {
                    let mut weights = Vec::new();
                    for pair in w.pairs::<String, f32>() {
                        let (k, v) = pair.map_err(|_| mlua::Error::runtime("blend_anim: weights are {clip_name = number, ...}"))?;
                        weights.push((k, v));
                    }
                    weights.sort_by(|a, b| a.0.cmp(&b.0));
                    let speed = o.as_ref().map(|t| get_f(t, "speed", 1.0)).unwrap_or(1.0);
                    s.lock().map(|mut g| g.commands.push(LuaCommand::BlendAnim { entity, weights, speed })).ok();
                    Ok(())
                })
                .map_err(e2s)?;
            cf.set("blend_anim", f).map_err(e2s)?;
        }
        getter!("get_anims", entity => String, |g| g.anim_names.get(&entity).cloned().unwrap_or_default());
        getter!("anim_finished", (entity, layer) => (String, Option<String>), |g| match layer {
            Some(l) => g.anim_finished.contains(&format!("{}#{}", entity, l.to_lowercase())),
            None => g.anim_finished.contains(&entity),
        });
        push_cmd!("set_node_rotation", (entity, node, rx, ry, rz) => (String, String, f32, f32, f32), LuaCommand::SetNodeRotation { entity, node, rot: [rx, ry, rz] });
        {
            let s = Arc::clone(&shared);
            let f = lua
                .create_function(move |_, (entity, node): (String, String)| {
                    let mut g = s.lock().map_err(|_| mlua::Error::runtime("engine state poisoned"))?;
                    let key = format!("{}/{}", entity, node);
                    match g.node_positions.get(&key).copied() {
                        Some(p) => Ok((Some(p[0]), Some(p[1]), Some(p[2]))),
                        None => {
                            g.commands.push(LuaCommand::TrackNode { entity, node });
                            Ok((None, None, None))
                        }
                    }
                })
                .map_err(e2s)?;
            cf.set("get_node_position", f).map_err(e2s)?;
        }
        getter!("get_bounds", entity => String, |g| match g.bounds.get(&entity) {
            Some(b) => (Some(b[0]), Some(b[1]), Some(b[2])),
            None => (None, None, None),
        });

        // ---- queries ----
        getter!("get_position", entity => String, |g| {
            let p = g.entity_positions.get(&entity).copied().unwrap_or([0.0, 0.0, 0.0]);
            (p[0], p[1], p[2])
        });
        getter!("get_camera", () => (), |g| (g.camera_pos[0], g.camera_pos[1], g.camera_pos[2], g.camera_forward[0], g.camera_forward[1], g.camera_forward[2]));
        getter!("get_crosshair_hit", () => (), |g| match g.crosshair_hit.clone() {
            Some((name, dist, pt)) => (Some(name), dist, pt[0], pt[1], pt[2]),
            None => (None, 0.0f32, 0.0f32, 0.0f32, 0.0f32),
        });
        {
            let s = Arc::clone(&shared);
            let f = lua
                .create_function(move |lua, (ox, oy, oz, dx, dy, dz, max, filter): (f32, f32, f32, f32, f32, f32, Option<f32>, Option<Value>)| {
                    let boxes = s.lock().map(|g| Arc::clone(&g.hitboxes)).unwrap_or_default();
                    let flt = RayFilter::from_value(filter);
                    let hits = raycast_boxes(&boxes, [ox, oy, oz], [dx, dy, dz], max.unwrap_or(120.0), &flt);
                    match hits.into_iter().next() {
                        Some((n, t, p, part)) => (n, t, p[0], p[1], p[2], part).into_lua_multi(lua),
                        None => Value::Nil.into_lua_multi(lua),
                    }
                })
                .map_err(e2s)?;
            cf.set("raycast", f).map_err(e2s)?;
        }
        {
            let s = Arc::clone(&shared);
            let f = lua
                .create_function(move |lua, (ox, oy, oz, dx, dy, dz, max, filter): (f32, f32, f32, f32, f32, f32, Option<f32>, Option<Value>)| {
                    let boxes = s.lock().map(|g| Arc::clone(&g.hitboxes)).unwrap_or_default();
                    let flt = RayFilter::from_value(filter);
                    let out = lua.create_table()?;
                    let mut seen = HashSet::new();
                    for (n, t, p, part) in raycast_boxes(&boxes, [ox, oy, oz], [dx, dy, dz], max.unwrap_or(120.0), &flt) {
                        if !seen.insert(n.clone()) {
                            continue;
                        }
                        let h = lua.create_table()?;
                        h.set("name", n)?;
                        h.set("dist", t)?;
                        h.set("x", p[0])?;
                        h.set("y", p[1])?;
                        h.set("z", p[2])?;
                        h.set("part", part)?;
                        out.push(h)?;
                    }
                    Ok(out)
                })
                .map_err(e2s)?;
            cf.set("raycast_all", f).map_err(e2s)?;
        }
        {
            // cf.find_path(x1, z1, x2, z2, { radius = 0.4, cell = 0.5, floor_y = 0, height = 1.8, step = 0.35,
            //   margin = 24, ignore = {"zombie_", "player"} }) -> { {x=, z=}, ... } (start .. goal) or nil
            let s = Arc::clone(&shared);
            let f = lua
                .create_function(move |lua, (x1, z1, x2, z2, opts): (f32, f32, f32, f32, Option<Table>)| {
                    let boxes = s.lock().map(|g| Arc::clone(&g.hitboxes)).unwrap_or_default();
                    let mut o = crate::nav::NavOpts::default();
                    let mut flt = RayFilter::default();
                    if let Some(t) = &opts {
                        let num = |k: &str, d: f32| t.get::<Option<f32>>(k).ok().flatten().unwrap_or(d);
                        o.cell = num("cell", o.cell);
                        o.radius = num("radius", o.radius);
                        o.floor_y = num("floor_y", o.floor_y);
                        o.height = num("height", o.height);
                        o.step = num("step", o.step);
                        o.margin = num("margin", o.margin);
                        flt = RayFilter::from_value(Some(Value::Table(t.clone())));
                    }
                    match crate::nav::find_path(&boxes, &|n| flt.accepts(n), [x1, z1], [x2, z2], &o) {
                        Some(pts) => {
                            let out = lua.create_table()?;
                            for (i, p) in pts.iter().enumerate() {
                                let pt = lua.create_table()?;
                                pt.set("x", p[0])?;
                                pt.set("z", p[1])?;
                                out.set(i + 1, pt)?;
                            }
                            Ok(Value::Table(out))
                        }
                        None => Ok(Value::Nil),
                    }
                })
                .map_err(e2s)?;
            cf.set("find_path", f).map_err(e2s)?;
        }

        // ---- input ----
        getter!("is_key_pressed", key => String, |g| g.pressed_keys.contains(&key));
        getter!("is_key_just_pressed", key => String, |g| g.just_pressed_keys.contains(&key));
        getter!("is_key_just_released", key => String, |g| g.just_released_keys.contains(&key));
        getter!("get_mouse_delta", () => (), |g| (g.mouse_delta[0], g.mouse_delta[1]));
        // cf.get_gamepad() -> connected, lx, ly, rx, ry, lt, rt  (sticks -1..1 with y up, triggers 0..1)
        getter!("get_gamepad", () => (), |g| match g.gamepad {
            Some(p) => (true, p[0], p[1], p[2], p[3], p[4], p[5]),
            None => (false, 0.0f32, 0.0f32, 0.0f32, 0.0f32, 0.0f32, 0.0f32),
        });
        getter!("get_mouse_wheel", () => (), |g| g.mouse_wheel);
        getter!("is_cursor_locked", () => (), |g| g.cursor_locked);
        getter!("get_screen_size", () => (), |g| (g.screen[0], g.screen[1]));
        getter!("get_time", () => (), |g| g.elapsed_secs);
        push_cmd!("set_cursor_locked", v => bool, LuaCommand::SetCursorLocked(v));

        // ---- camera ----
        push_cmd!("set_camera", (x, y, z, yaw, pitch, roll) => (f32, f32, f32, Option<f32>, Option<f32>, Option<f32>),
            LuaCommand::SetCamera { pos: [x, y, z], yaw: yaw.unwrap_or(0.0), pitch: pitch.unwrap_or(0.0), roll: roll.unwrap_or(0.0) });
        push_cmd!("set_fov", d => f32, LuaCommand::SetFov { degrees: d });

        // ---- UI / HUD ----
        for kind in ["ui", "ui_rect", "ui_text", "ui_image", "ui_button"] {
            let s = Arc::clone(&shared);
            let k = kind.trim_start_matches("ui_").trim_start_matches("ui").to_string();
            let f = lua
                .create_function(move |_, (id, opts): (String, Option<Table>)| {
                    let o = match opts {
                        Some(t) => parse_ui_opts(&k, &t),
                        None => UiOpts { kind: k.clone(), ..Default::default() },
                    };
                    s.lock().map(|mut g| g.commands.push(LuaCommand::Ui { id, opts: Box::new(o) })).ok();
                    Ok(())
                })
                .map_err(e2s)?;
            cf.set(kind, f).map_err(e2s)?;
        }
        push_cmd!("ui_remove", id => String, LuaCommand::UiRemove { id });
        getter!("ui_clicked", id => String, |g| g.ui_clicked.contains(&id));
        getter!("ui_hovered", id => String, |g| g.ui_hovered.contains(&id));

        // ---- audio ----
        push_cmd!("play_sound", (wav_path, volume, speed, bus) => (String, Option<f32>, Option<f32>, Option<String>),
            LuaCommand::PlaySound { wav_path, volume: volume.unwrap_or(1.0), speed: speed.unwrap_or(1.0), bus });
        push_cmd!("play_loop", (id, wav_path, volume, speed, bus) => (String, String, Option<f32>, Option<f32>, Option<String>),
            LuaCommand::PlayLoop { id, wav_path, volume: volume.unwrap_or(1.0), speed: speed.unwrap_or(1.0), bus });
        {
            // cf.set_volume("music"|"sfx"|"master", 0..1): every sound on that bus changes at once (options menus).
            let s = Arc::clone(&shared);
            let f = lua
                .create_function(move |_, (bus, v): (String, f32)| {
                    let bus = bus.to_lowercase();
                    if !matches!(bus.as_str(), "master" | "music" | "sfx") {
                        return Err(mlua::Error::runtime(format!("set_volume: bus '{}' must be master, music or sfx", bus)));
                    }
                    let v = v.clamp(0.0, 1.0);
                    if let Ok(mut g) = s.lock() {
                        g.bus_volumes.insert(bus.clone(), v);
                        g.commands.push(LuaCommand::SetBusVolume { bus, volume: v });
                    }
                    Ok(())
                })
                .map_err(e2s)?;
            cf.set("set_volume", f).map_err(e2s)?;
        }
        // ---- character controller ----
        {
            let s = Arc::clone(&shared);
            let f = lua
                .create_function(move |lua, (name, o): (String, Option<Table>)| {
                    let (pos, opts) = match o {
                        Some(t) => {
                            let pos = [get_f(&t, "x", 0.0), get_f(&t, "y", 0.0), get_f(&t, "z", 0.0)];
                            let opts: crate::controller::ControllerOpts = lua
                                .from_value(Value::Table(t))
                                .map_err(|e| mlua::Error::runtime(format!("spawn_controller options: {}", e)))?;
                            (pos, opts)
                        }
                        None => ([0.0; 3], Default::default()),
                    };
                    s.lock().map(|mut g| g.commands.push(LuaCommand::SpawnController { name: name.clone(), pos, opts: Box::new(opts) })).ok();
                    Ok(name)
                })
                .map_err(e2s)?;
            cf.set("spawn_controller", f).map_err(e2s)?;
        }
        {
            let s = Arc::clone(&shared);
            let f = lua
                .create_function(move |lua, (name, t): (String, Table)| {
                    let opts: crate::controller::ControllerOpts =
                        lua.from_value(Value::Table(t)).map_err(|e| mlua::Error::runtime(format!("controller_set options: {}", e)))?;
                    s.lock().map(|mut g| g.commands.push(LuaCommand::ControllerSet { name, opts: Box::new(opts) })).ok();
                    Ok(())
                })
                .map_err(e2s)?;
            cf.set("controller_set", f).map_err(e2s)?;
        }
        {
            let s = Arc::clone(&shared);
            let f = lua
                .create_function(move |_, (name, t): (String, Table)| {
                    let mv = [get_f(&t, "x", 0.0), get_f(&t, "z", 0.0)];
                    let (jump, sprint) = (get_b(&t, "jump", false), get_b(&t, "sprint", false));
                    s.lock().map(|mut g| g.commands.push(LuaCommand::ControllerInput { name, mv, jump, sprint })).ok();
                    Ok(())
                })
                .map_err(e2s)?;
            cf.set("controller_input", f).map_err(e2s)?;
        }
        {
            let s = Arc::clone(&shared);
            let f = lua
                .create_function(move |lua, name: String| {
                    let g = s.lock().map_err(|_| mlua::Error::runtime("engine state poisoned"))?;
                    let Some(c) = g.controllers.get(&name).copied() else { return Ok(Value::Nil) };
                    let t = lua.create_table()?;
                    t.set("x", c.pos[0])?;
                    t.set("y", c.pos[1])?;
                    t.set("z", c.pos[2])?;
                    t.set("vx", c.vel[0])?;
                    t.set("vy", c.vel[1])?;
                    t.set("vz", c.vel[2])?;
                    t.set("yaw", c.yaw)?;
                    t.set("pitch", c.pitch)?;
                    t.set("grounded", c.grounded)?;
                    t.set("sprinting", c.sprinting)?;
                    let sp = (c.vel[0] * c.vel[0] + c.vel[2] * c.vel[2]).sqrt();
                    t.set("speed", sp)?;
                    t.set("moving", sp > 0.3)?;
                    Ok(Value::Table(t))
                })
                .map_err(e2s)?;
            cf.set("controller_state", f).map_err(e2s)?;
        }
        getter!("get_volume", bus => String, |g| g.bus_volumes.get(&bus.to_lowercase()).copied().unwrap_or(1.0));
        push_cmd!("stop_sound", id => String, LuaCommand::StopSound { id });
        push_cmd!("set_sound_volume", (id, v) => (String, f32), LuaCommand::SetSoundVolume { id, volume: v });

        // ---- environment ----
        {
            let s = Arc::clone(&shared);
            let f = lua
                .create_function(move |_, (c, density): (Value, f32)| {
                    let c = color_of(&c).unwrap_or([0.05, 0.07, 0.11, 1.0]);
                    s.lock().map(|mut g| g.commands.push(LuaCommand::SetFog { color: [c[0], c[1], c[2]], density })).ok();
                    Ok(())
                })
                .map_err(e2s)?;
            cf.set("set_fog", f).map_err(e2s)?;
        }
        {
            let s = Arc::clone(&shared);
            let f = lua
                .create_function(move |_, c: Value| {
                    let c = color_of(&c).unwrap_or([0.0, 0.0, 0.0, 1.0]);
                    s.lock().map(|mut g| g.commands.push(LuaCommand::SetSkyColor([c[0], c[1], c[2]]))).ok();
                    Ok(())
                })
                .map_err(e2s)?;
            cf.set("set_sky_color", f).map_err(e2s)?;
        }
        {
            let s = Arc::clone(&shared);
            let f = lua
                .create_function(move |_, (c, b): (Value, f32)| {
                    let c = color_of(&c).unwrap_or([1.0; 4]);
                    s.lock().map(|mut g| g.commands.push(LuaCommand::SetAmbient { color: [c[0], c[1], c[2]], brightness: b })).ok();
                    Ok(())
                })
                .map_err(e2s)?;
            cf.set("set_ambient", f).map_err(e2s)?;
        }
        push_cmd!("set_exposure", ev => f32, LuaCommand::SetExposure(ev));
        push_cmd!("set_bloom", v => f32, LuaCommand::SetBloom(v));
        {
            // cf.set_graphics{ preset = "high", ssao = true, anti_aliasing = "taa", depth_of_field = {8, 2.8}, ... }
            use mlua::LuaSerdeExt;
            let s = Arc::clone(&shared);
            let f = lua
                .create_function(move |lua, t: Value| {
                    let gs: crate::scene::GraphicsSettings = lua.from_value(t)?;
                    s.lock().map(|mut g| g.commands.push(LuaCommand::SetGraphics(gs))).ok();
                    Ok(())
                })
                .map_err(e2s)?;
            cf.set("set_graphics", f).map_err(e2s)?;
        }
        push_cmd!("set_skybox", (path, b) => (Option<String>, Option<f32>), LuaCommand::SetSkybox { path, brightness: b.unwrap_or(1.0) });
        {
            let s = Arc::clone(&shared);
            let f = lua
                .create_function(move |_, t: Option<Table>| {
                    let r = t.map(|t| RainOpts {
                        count: get_f(&t, "count", 900.0).clamp(0.0, 6000.0) as usize,
                        area: get_f(&t, "area", 56.0),
                        height: get_f(&t, "height", 24.0),
                        speed: get_f(&t, "speed", 24.0),
                        length: get_f(&t, "length", 0.55),
                        color: {
                            let mut c = get_color(&t, "color").unwrap_or([0.576, 0.773, 0.992, 1.0]);
                            c[3] = get_f(&t, "opacity", 0.28);
                            c
                        },
                    });
                    s.lock().map(|mut g| g.commands.push(LuaCommand::SetRain(r))).ok();
                    Ok(())
                })
                .map_err(e2s)?;
            cf.set("set_rain", f).map_err(e2s)?;
        }
        push_cmd!("quit", () => (), LuaCommand::Quit);

        lua.globals().set("cf", cf).map_err(e2s)?;
        Ok(())
    }

    /// cf.load_json("data/level.json") -> Lua table (path relative to the assets folder).
    fn install_json(lua: &Lua, asset_root: PathBuf) -> Result<(), String> {
        use mlua::LuaSerdeExt;
        let cf: Table = lua.globals().get("cf").map_err(|e| e.to_string())?;
        let json_root = asset_root.clone();
        let f = lua
            .create_function(move |lua, path: String| {
                let p = json_root.join(&path);
                let raw = std::fs::read_to_string(&p).map_err(|e| mlua::Error::runtime(format!("cf.load_json: cannot read {}: {}", p.display(), e)))?;
                let v: serde_json::Value = serde_json::from_str(&raw).map_err(|e| mlua::Error::runtime(format!("cf.load_json: bad JSON in {}: {}", path, e)))?;
                lua.to_value_with(&v, mlua::serde::SerializeOptions::new().serialize_none_to_null(false).serialize_unit_to_null(false))
            })
            .map_err(|e| e.to_string())?;
        cf.set("load_json", f).map_err(|e| e.to_string())?;

        // Save games: cf.save_data("slot1", table) / cf.load_data("slot1") -> table or nil.
        // Files go to the user's save folder (%APPDATA%/CodeForgeGames/<game>/), never into the game folder,
        // so installed games can save too. Keys are letters, digits, - and _.
        let game = asset_root
            .parent()
            .and_then(|p| p.file_name())
            .map(|n| n.to_string_lossy().to_string())
            .unwrap_or_else(|| "game".into());
        let base = std::env::var_os("APPDATA")
            .or_else(|| std::env::var_os("XDG_DATA_HOME"))
            .map(PathBuf::from)
            .or_else(|| std::env::var_os("HOME").map(|h| PathBuf::from(h).join(".local").join("share")))
            .unwrap_or_else(|| PathBuf::from("."))
            .join("CodeForgeGames")
            .join(game.replace(|c: char| !(c.is_ascii_alphanumeric() || c == '-' || c == '_' || c == ' '), "_"));
        let key_path = {
            let base = base.clone();
            move |key: &str| -> mlua::Result<PathBuf> {
                if key.is_empty() || key.len() > 64 || !key.chars().all(|c| c.is_ascii_alphanumeric() || c == '-' || c == '_') {
                    return Err(mlua::Error::runtime("save key must be 1-64 letters, digits, - or _"));
                }
                Ok(base.join(format!("{}.json", key)))
            }
        };
        let kp = key_path.clone();
        let save = lua
            .create_function(move |lua, (key, data): (String, Value)| {
                let p = kp(&key)?;
                let v: serde_json::Value = lua.from_value(data)?;
                if let Some(d) = p.parent() {
                    std::fs::create_dir_all(d).map_err(|e| mlua::Error::runtime(format!("cf.save_data: {}", e)))?;
                }
                let tmp = p.with_extension("json.tmp");
                std::fs::write(&tmp, serde_json::to_vec_pretty(&v).unwrap_or_default()).map_err(|e| mlua::Error::runtime(format!("cf.save_data: {}", e)))?;
                std::fs::rename(&tmp, &p).map_err(|e| mlua::Error::runtime(format!("cf.save_data: {}", e)))?;
                Ok(true)
            })
            .map_err(|e| e.to_string())?;
        cf.set("save_data", save).map_err(|e| e.to_string())?;
        let load = lua
            .create_function(move |lua, key: String| {
                let p = key_path(&key)?;
                match std::fs::read_to_string(&p) {
                    Ok(raw) => match serde_json::from_str::<serde_json::Value>(&raw) {
                        Ok(v) => lua.to_value_with(&v, mlua::serde::SerializeOptions::new().serialize_none_to_null(false).serialize_unit_to_null(false)),
                        Err(_) => Ok(Value::Nil),
                    },
                    Err(_) => Ok(Value::Nil),
                }
            })
            .map_err(|e| e.to_string())?;
        cf.set("load_data", load).map_err(|e| e.to_string())?;
        Ok(())
    }

    fn newest_script_mtime(&self) -> Option<SystemTime> {
        let dir = self.script_path.parent()?;
        let mut newest = std::fs::metadata(&self.script_path).ok().and_then(|m| m.modified().ok());
        if let Ok(rd) = std::fs::read_dir(dir) {
            for e in rd.flatten() {
                if e.path().extension().map(|x| x == "lua" || x == "luau").unwrap_or(false) {
                    if let Some(m) = e.metadata().ok().and_then(|m| m.modified().ok()) {
                        if newest.map(|n| m > n).unwrap_or(true) {
                            newest = Some(m);
                        }
                    }
                }
            }
        }
        newest
    }

    pub fn load_script(&mut self) -> Result<(), String> {
        let code = std::fs::read_to_string(&self.script_path)
            .map_err(|e| format!("Failed reading Lua {}: {}", self.script_path.display(), e))?;
        self.last_modified = self.newest_script_mtime();
        // Forget required modules so edited modules are re-read on hot reload.
        if let Ok(fresh) = self.lua.create_table() {
            let _ = self.lua.set_named_registry_value(MODULE_CACHE, fresh);
        }
        self.lua
            .load(&code)
            .set_name(format!("@{}", self.script_path.file_name().map(|f| f.to_string_lossy().to_string()).unwrap_or_default()))
            .eval::<Value>()
            .map_err(|e| format!("Lua exec error: {}", e))
            .map(|ret| {
                // A main script written as a module (return M with M.on_start/M.on_update) works too.
                if let Value::Table(m) = ret {
                    let g = self.lua.globals();
                    for f in ["on_start", "on_update", "on_collision"] {
                        if g.get::<mlua::Function>(f).is_err() {
                            if let Ok(func) = m.get::<mlua::Function>(f) {
                                let _ = g.set(f, func);
                            }
                        }
                    }
                }
            })?;
        if let Ok(on_start) = self.lua.globals().get::<mlua::Function>("on_start") {
            on_start.call::<()>(()).map_err(|e| format!("Lua on_start error: {}", e))?;
        }
        Ok(())
    }

    pub fn check_hot_reload(&mut self) -> bool {
        let newest = self.newest_script_mtime();
        if let (Some(n), Some(prev)) = (newest, self.last_modified) {
            if n > prev {
                if let Err(e) = self.load_script() {
                    self.last_modified = newest;
                    eprintln!("[Lua Hot-Reload Error] {}", e);
                    self.push_error(e);
                } else {
                    println!("[Lua Hot-Reload] Reloaded {}", self.script_path.display());
                    return true;
                }
            }
        }
        false
    }

    fn push_error(&self, e: String) {
        if let Ok(mut g) = self.shared.lock() {
            if g.errors.len() < 64 {
                g.errors.push(e);
            }
        }
    }

    pub fn tick(&mut self, dt: f32) -> Vec<LuaCommand> {
        if let Ok(mut g) = self.shared.lock() {
            g.elapsed_secs += dt as f64;
        }
        if let Ok(on_update) = self.lua.globals().get::<mlua::Function>("on_update") {
            if let Err(e) = on_update.call::<()>(dt) {
                let msg = format!("on_update: {}", e);
                eprintln!("[Lua Error] {}", msg);
                self.push_error(msg);
            }
        }
        self.drain_commands()
    }

    pub fn notify_collision(&mut self, a: &str, b: &str) -> Vec<LuaCommand> {
        if let Ok(cb) = self.lua.globals().get::<mlua::Function>("on_collision") {
            if let Err(e) = cb.call::<()>((a.to_string(), b.to_string())) {
                self.push_error(format!("on_collision: {}", e));
            }
        }
        self.drain_commands()
    }

    pub fn drain_commands(&self) -> Vec<LuaCommand> {
        if let Ok(mut g) = self.shared.lock() {
            std::mem::take(&mut g.commands)
        } else {
            Vec::new()
        }
    }

    pub fn take_errors(&self) -> Vec<String> {
        self.shared.lock().map(|mut g| std::mem::take(&mut g.errors)).unwrap_or_default()
    }
}

use mlua::IntoLuaMulti;

/// Registry key of the `require` module cache.
const MODULE_CACHE: &str = "codeforge_modules";

pub fn validate_lua_file(path: &Path) -> Result<(), String> {
    let code = std::fs::read_to_string(path).map_err(|e| format!("Cannot read {}: {}", path.display(), e))?;
    let lua = Lua::new();
    lua.load(&code).set_name(path.to_string_lossy()).into_function().map(|_| ()).map_err(|e| e.to_string())
}
