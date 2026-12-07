use serde::{Deserialize, Serialize};
use std::path::Path;

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct TerrainData {
    #[serde(default = "default_grid")]
    pub grid_size: usize, // e.g. 33 (33x33 vertices)
    #[serde(default = "default_world_size")]
    pub world_size: f32, // e.g. 48.0 meters
    #[serde(default = "default_max_h")]
    pub max_height: f32,
    #[serde(default)]
    pub heights: Vec<f32>, // length = grid_size * grid_size
}

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct SceneJoint {
    pub name: String,
    #[serde(default = "default_joint_kind")]
    pub kind: String, // "fixed" | "revolute" | "spherical" | "prismatic"
    pub body_a: String,
    pub body_b: String,
    #[serde(default)]
    pub anchor_a: [f32; 3],
    #[serde(default)]
    pub anchor_b: [f32; 3],
    #[serde(default = "default_axis")]
    pub axis: [f32; 3],
}

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct SceneManifest {
    #[serde(default = "default_name")]
    pub name: String,
    #[serde(default = "default_version")]
    pub version: u32,
    #[serde(default = "default_gravity")]
    pub gravity: [f32; 3],
    #[serde(default = "default_ambient")]
    pub ambient_light: f32,
    #[serde(default = "default_sky")]
    pub sky_color: [f32; 3],
    #[serde(default)]
    pub fog_density: f32,
    #[serde(default = "default_sky")]
    pub fog_color: [f32; 3],
    #[serde(default)]
    pub lua_scripts: Vec<String>,
    #[serde(default)]
    pub wgsl_shader: Option<String>,
    #[serde(default)]
    pub nav_waypoints: Vec<[f32; 3]>,
    #[serde(default)]
    pub terrain: Option<TerrainData>,
    #[serde(default)]
    pub joints: Vec<SceneJoint>,
    #[serde(default)]
    pub entities: Vec<SceneEntity>,
    /// "bevy" (lumens, default exposure) or "three" (three.js candela-style numbers, exposure 1:1).
    #[serde(default = "default_light_units")]
    pub light_units: String,
    #[serde(default)]
    pub exposure_ev100: Option<f32>,
    /// three.js renderer.toneMappingExposure (1.2 = 20% brighter). Wins over exposure_ev100.
    #[serde(default)]
    pub exposure: Option<f32>,
    /// Image-based light from the skybox (three.js scene.environment). 1.0 = three.js default; 0 = off.
    #[serde(default)]
    pub environment_intensity: Option<f32>,
    #[serde(default)]
    pub bloom: Option<f32>,
    #[serde(default)]
    pub tonemapping: Option<String>,
    #[serde(default)]
    pub skybox: Option<String>,
    #[serde(default = "default_one")]
    pub skybox_brightness: f32,
    #[serde(default)]
    pub ambient_color: Option<[f32; 3]>,
    #[serde(default = "default_fov")]
    pub camera_fov: f32,
    #[serde(default = "default_near")]
    pub camera_near: f32,
    #[serde(default = "default_far")]
    pub camera_far: f32,
    #[serde(default = "default_title")]
    pub window_title: String,
    /// Show the engine's demo HUD line and "+" crosshair (turn off when the game draws its own HUD).
    #[serde(default = "default_true")]
    pub default_hud: bool,
    /// Built-in right-drag fly camera (off once a script calls cf.set_camera).
    #[serde(default = "default_true")]
    pub fly_camera: bool,
    /// Wait for the monitor refresh (no tearing). false = uncapped frame rate (benchmarks).
    #[serde(default = "default_true")]
    pub vsync: bool,
    /// Window size in pixels, e.g. [1920, 1080]. Default 1280x720.
    #[serde(default)]
    pub resolution: Option<[u32; 2]>,
    /// "windowed" (default), "borderless" (borderless fullscreen) or "fullscreen".
    #[serde(default)]
    pub window_mode: Option<String>,
    /// Sun/moon shadow quality. Map size in pixels (512-8192, default 2048) and how far from the camera shadows reach (metres, default min(camera_far, 100)).
    #[serde(default)]
    pub shadow_map_size: Option<u32>,
    #[serde(default)]
    pub shadow_distance: Option<f32>,
    /// Post-processing and quality (see GraphicsSettings). Missing = the "medium" preset (FXAA only).
    #[serde(default)]
    pub graphics: Option<GraphicsSettings>,
    /// Starting volume per bus (0-1): {"master": 1, "music": 0.6, "sfx": 1}. Games change them with cf.set_volume.
    #[serde(default)]
    pub audio: Option<std::collections::HashMap<String, f32>>,
}

/// One level of detail: this model is shown from `dist` metres on.
#[derive(Debug, Clone, Default, Serialize, Deserialize)]
pub struct LodSpec {
    pub model: String,
    pub dist: f32,
}

/// Camera effects. `preset` picks defaults, every other field overrides the preset.
///   low    : no anti-aliasing
///   medium : FXAA (default)
///   high   : SMAA + SSAO + light sharpening
///   ultra  : TAA + SSAO (high quality) + sharpening
#[derive(Debug, Clone, Default, Serialize, Deserialize)]
pub struct GraphicsSettings {
    #[serde(default)]
    pub preset: Option<String>,
    /// "off" | "fxaa" | "smaa" | "taa" | "msaa4"
    #[serde(default)]
    pub anti_aliasing: Option<String>,
    /// Screen-space ambient occlusion (contact shadows in corners and creases).
    #[serde(default)]
    pub ssao: Option<bool>,
    /// Screen-space reflections. Switches the scene to deferred rendering; scene-load only, not for custom WGSL materials.
    #[serde(default)]
    pub ssr: Option<bool>,
    /// Depth of field: [focus distance in metres, aperture f-stops (lower = blurrier, e.g. 2.8)].
    #[serde(default)]
    pub depth_of_field: Option<[f32; 2]>,
    /// Motion blur shutter angle 0..1 (0.5 = film look). 0 = off.
    #[serde(default)]
    pub motion_blur: Option<f32>,
    /// Volumetric fog / god rays density (e.g. 0.05). 0 = off. Lit by the directional lights.
    #[serde(default)]
    pub volumetric_fog: Option<f32>,
    /// Chromatic aberration intensity (e.g. 0.02). 0 = off.
    #[serde(default)]
    pub chromatic_aberration: Option<f32>,
    /// Contrast-adaptive sharpening 0..1. 0 = off.
    #[serde(default)]
    pub sharpening: Option<f32>,
}

/// The effective settings after the preset is applied.
#[derive(Debug, Clone, PartialEq)]
pub struct ResolvedGraphics {
    pub anti_aliasing: String,
    pub ssao: bool,
    pub ssao_ultra: bool,
    pub ssr: bool,
    pub depth_of_field: Option<[f32; 2]>,
    pub motion_blur: f32,
    pub volumetric_fog: f32,
    pub chromatic_aberration: f32,
    pub sharpening: f32,
}

impl GraphicsSettings {
    pub fn resolve(&self) -> ResolvedGraphics {
        let preset = self.preset.as_deref().unwrap_or("medium").to_ascii_lowercase();
        let (aa, ssao, ultra, sharp) = match preset.as_str() {
            "low" => ("off", false, false, 0.0),
            "high" => ("smaa", true, false, 0.3),
            "ultra" => ("taa", true, true, 0.5),
            _ => ("fxaa", false, false, 0.0),
        };
        ResolvedGraphics {
            anti_aliasing: self.anti_aliasing.clone().unwrap_or_else(|| aa.to_string()).to_ascii_lowercase(),
            ssao: self.ssao.unwrap_or(ssao),
            ssao_ultra: ultra,
            ssr: self.ssr.unwrap_or(false),
            depth_of_field: self.depth_of_field,
            motion_blur: self.motion_blur.unwrap_or(0.0).clamp(0.0, 1.0),
            volumetric_fog: self.volumetric_fog.unwrap_or(0.0).max(0.0),
            chromatic_aberration: self.chromatic_aberration.unwrap_or(0.0).max(0.0),
            sharpening: self.sharpening.unwrap_or(sharp).clamp(0.0, 1.0),
        }
    }
    /// Lay `other`'s set fields over this one (runtime cf.set_graphics changes only what it names).
    pub fn merge(&mut self, other: &GraphicsSettings) {
        macro_rules! m { ($($f:ident),*) => { $( if other.$f.is_some() { self.$f = other.$f.clone(); } )* } }
        if other.preset.is_some() {
            *self = GraphicsSettings { preset: other.preset.clone(), ..Default::default() };
        }
        m!(anti_aliasing, ssao, ssr, depth_of_field, motion_blur, volumetric_fog, chromatic_aberration, sharpening);
    }
}

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct SceneEntity {
    pub name: String,
    /// Draw distance: hidden when the camera is farther than this (metres).
    #[serde(default)]
    pub cull_distance: Option<f32>,
    /// Simpler models by distance: [{"model": "models/x_lod1.glb", "dist": 25}, ...].
    #[serde(default)]
    pub lods: Vec<LodSpec>,
    #[serde(default)]
    pub parent: Option<String>,
    #[serde(default = "default_kind")]
    pub kind: String, // "box" | "sphere" | "cylinder" | "capsule" | "glb" | "sprite_2d" | "player" | "point_light" | "spot_light" | "directional_light" | "audio_source" | "trigger" | "empty"
    #[serde(default = "default_true")]
    pub visible: bool,
    #[serde(default)]
    pub position: [f32; 3],
    #[serde(default)]
    pub rotation: [f32; 3],
    #[serde(default = "default_scale")]
    pub scale: [f32; 3],
    #[serde(default = "default_color")]
    pub color: [f32; 4],
    #[serde(default)]
    pub emissive: Option<[f32; 4]>,
    #[serde(default = "default_roughness")]
    pub roughness: f32,
    #[serde(default = "default_metallic")]
    pub metallic: f32,
    #[serde(default = "default_physics")]
    pub physics: String,
    #[serde(default)]
    pub mass: Option<f32>,
    #[serde(default = "default_restitution")]
    pub restitution: f32,
    #[serde(default = "default_friction")]
    pub friction: f32,
    #[serde(default = "default_one")]
    pub gravity_scale: f32,
    #[serde(default)]
    pub is_sensor: bool,
    #[serde(default)]
    pub light_intensity: Option<f32>,
    #[serde(default)]
    pub light_range: Option<f32>,
    #[serde(default)]
    pub glb_path: Option<String>,
    #[serde(default)]
    pub audio_path: Option<String>,
    #[serde(default = "default_one")]
    pub audio_volume: f32,
    #[serde(default = "default_true")]
    pub audio_spatial: bool,
    #[serde(default = "default_true")]
    pub audio_loop: bool,
    /// "music" or "sfx" (default: music when the file name says music/theme, else sfx).
    #[serde(default)]
    pub audio_bus: Option<String>,
    #[serde(default)]
    pub shader: Option<String>,
    #[serde(default)]
    pub lua_script: Option<String>,
    #[serde(default)]
    pub anim_state_machine: Option<serde_json::Value>,
    #[serde(default)]
    pub tags: Vec<String>,
    // ---- extended fields (all optional) ----
    #[serde(default)]
    pub fit_height: Option<f32>,
    #[serde(default)]
    pub fit_max: Option<f32>,
    #[serde(default)]
    pub ground: bool,
    #[serde(default)]
    pub texture: Option<String>,
    #[serde(default)]
    pub normal_map: Option<String>,
    #[serde(default)]
    pub ao_map: Option<String>,
    #[serde(default)]
    pub uv_repeat: Option<[f32; 2]>,
    #[serde(default)]
    pub unlit: bool,
    #[serde(default = "default_one")]
    pub opacity: f32,
    #[serde(default)]
    pub additive: bool,
    #[serde(default)]
    pub double_sided: bool,
    #[serde(default = "default_one")]
    pub emissive_strength: f32,
    #[serde(default)]
    pub light_angle: Option<f32>,
    #[serde(default)]
    pub light_penumbra: Option<f32>,
    #[serde(default)]
    pub light_shadows: Option<bool>,
    #[serde(default = "default_true")]
    pub hit: bool,
    #[serde(default = "default_true")]
    pub shadows: bool,
    #[serde(default)]
    pub radius: Option<f32>,
    #[serde(default)]
    pub height: Option<f32>,
    #[serde(default)]
    pub inner: Option<f32>,
    #[serde(default)]
    pub anim: Option<String>,
}

fn default_grid() -> usize { 33 }
fn default_world_size() -> f32 { 48.0 }
fn default_max_h() -> f32 { 8.0 }
fn default_joint_kind() -> String { "spherical".to_string() }
fn default_axis() -> [f32; 3] { [1.0, 0.0, 0.0] }
fn default_name() -> String { "CodeForge Scene".to_string() }
fn default_version() -> u32 { 3 }
fn default_gravity() -> [f32; 3] { [0.0, -9.81, 0.0] }
fn default_ambient() -> f32 { 0.45 }
fn default_sky() -> [f32; 3] { [0.07, 0.10, 0.16] }
fn default_kind() -> String { "box".to_string() }
fn default_scale() -> [f32; 3] { [1.0, 1.0, 1.0] }
fn default_color() -> [f32; 4] { [0.75, 0.78, 0.82, 1.0] }
fn default_physics() -> String { "static".to_string() }
fn default_true() -> bool { true }
fn default_roughness() -> f32 { 0.65 }
fn default_metallic() -> f32 { 0.15 }
fn default_restitution() -> f32 { 0.35 }
fn default_friction() -> f32 { 0.6 }
fn default_one() -> f32 { 1.0 }
fn default_light_units() -> String { "bevy".to_string() }
fn default_fov() -> f32 { 60.0 }
fn default_near() -> f32 { 0.1 }
fn default_far() -> f32 { 1000.0 }
fn default_title() -> String { String::new() }

pub fn load_scene_manifest(path: &Path) -> Result<SceneManifest, String> {
    let raw = std::fs::read_to_string(path)
        .map_err(|e| format!("Failed to read scene {}: {}", path.display(), e))?;
    serde_json::from_str::<SceneManifest>(&raw)
        .map_err(|e| format!("Invalid scene JSON {}: {}", path.display(), e))
}
