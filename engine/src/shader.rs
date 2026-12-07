use bevy::prelude::*;
use bevy::render::render_resource::{AsBindGroup, ShaderType};
use bevy::shader::ShaderRef;

#[derive(Clone, Copy, Debug, ShaderType)]
pub struct CodeForgeMaterialUniform {
    pub base_color: Vec4,
    pub emissive_color: Vec4,
    pub rim_power: f32,
    pub pulse_speed: f32,
    pub grit_strength: f32,
    pub _pad: f32,
}

#[derive(Asset, TypePath, AsBindGroup, Debug, Clone)]
pub struct CodeForgeMaterial {
    #[uniform(0)]
    pub uniform: CodeForgeMaterialUniform,
}

impl Material for CodeForgeMaterial {
    fn fragment_shader() -> ShaderRef {
        "shaders/codeforge_custom.wgsl".into()
    }
}

/// Offline WGSL syntax + type + uniformity validator using `naga` (the exact WGSL compiler in wgpu).
pub fn validate_wgsl_source(source: &str) -> Result<usize, String> {
    let module = naga::front::wgsl::parse_str(source)
        .map_err(|e| e.emit_to_string(source))?;
    let mut validator = naga::valid::Validator::new(
        naga::valid::ValidationFlags::all(),
        naga::valid::Capabilities::all(),
    );
    validator
        .validate(&module)
        .map_err(|e| format!("WGSL validation error: {:?}", e))?;
    Ok(module.entry_points.len())
}
