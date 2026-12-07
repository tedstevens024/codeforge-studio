// Standalone WGSL Fragment Shader — Energy Shield (validates cleanly with naga)
struct Uniforms {
    time: f32,
    rim_power: f32,
    _pad0: f32,
    _pad1: f32,
    color: vec4<f32>,
};

@group(0) @binding(0)
var<uniform> u: Uniforms;

@fragment
fn fs_main(@location(0) uv: vec2<f32>, @location(1) normal: vec3<f32>) -> @location(0) vec4<f32> {
    let scan = 0.5 + 0.5 * sin(uv.y * 40.0 - u.time * 6.0);
    let view_dir = normalize(vec3<f32>(0.0, 0.2, 1.0));
    let fresnel = pow(1.0 - max(dot(normalize(normal), view_dir), 0.0), max(u.rim_power, 1.0));
    let glow = u.color.rgb * (0.35 + 0.65 * fresnel) * (0.75 + 0.25 * scan);
    return vec4<f32>(glow, clamp(0.25 + fresnel * 0.75, 0.0, 1.0));
}
