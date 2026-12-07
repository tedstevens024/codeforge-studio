// CodeForge Custom WGSL Shader — PS3/2016 Stylized Rim-Lit Energy & Gritty Surface
#import bevy_pbr::forward_io::VertexOutput
#import bevy_pbr::mesh_view_bindings::globals

struct CodeForgeMaterialUniform {
    base_color: vec4<f32>,
    emissive_color: vec4<f32>,
    rim_power: f32,
    pulse_speed: f32,
    grit_strength: f32,
    _pad: f32,
};

@group(2) @binding(0)
var<uniform> mat: CodeForgeMaterialUniform;

fn hash21(p: vec2<f32>) -> f32 {
    let p2 = fract(p * vec2<f32>(123.34, 456.21));
    let d = dot(p2, p2 + 45.32);
    return fract((p2.x + p2.y) * d);
}

@fragment
fn fragment(in: VertexOutput) -> @location(0) vec4<f32> {
    let n = normalize(in.world_normal);
    let light_dir = normalize(vec3<f32>(0.45, 0.82, 0.35));
    let ndotl = max(dot(n, light_dir), 0.12);

    // Subtle procedural grit from world-space coordinates
    let grain = (hash21(floor(in.world_position.xz * 24.0)) - 0.5) * mat.grit_strength;

    // Animated rim/emissive pulse
    let pulse = 0.55 + 0.45 * sin(globals.time * mat.pulse_speed);
    let view_approx = normalize(vec3<f32>(0.0, 0.4, 1.0));
    let rim = pow(1.0 - max(dot(n, view_approx), 0.0), max(mat.rim_power, 1.0));

    let lit = mat.base_color.rgb * (ndotl + grain) + mat.emissive_color.rgb * rim * pulse;
    return vec4<f32>(max(lit, vec3<f32>(0.0)), mat.base_color.a);
}
