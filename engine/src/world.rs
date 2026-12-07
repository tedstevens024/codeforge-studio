// CodeForge world layer: one spawn path for scene files and Lua (`cf.spawn`), plus the systems
// behind the scripting API (model fitting, animations, raycast boxes, UI, audio, particles,
// rain, skybox). Lua commands are applied here by an exclusive system with full World access.
use crate::lua_runtime::{HitBox, LuaCommand, RainOpts, SpawnOpts, UiOpts, UiVal};
use crate::shader::{CodeForgeMaterial, CodeForgeMaterialUniform};
use bevy::animation::{AnimationTargetId, RepeatAnimation};
use bevy::audio::{AudioSink, AudioSinkPlayback, PlaybackMode, Volume};
use bevy::camera::primitives::Aabb;
use bevy::gltf::Gltf;
use bevy::image::{ImageAddressMode, ImageLoaderSettings, ImageSampler, ImageSamplerDescriptor};
use bevy::light::{NotShadowCaster, NotShadowReceiver};
use bevy::math::Affine2;
use bevy::prelude::*;
use bevy::ui::{UiTransform, Val2};
use bevy::window::{CursorGrabMode, CursorOptions, PrimaryWindow};
use bevy_rapier3d::prelude::*;
use std::collections::{HashMap, HashSet};
use std::sync::Arc;
use std::time::Duration;

#[derive(Component)]
pub struct NamedEntity(pub String);

#[derive(Component)]
pub struct Hittable;

#[derive(Component)]
pub struct FpsCamera {
    pub yaw: f32,
    pub pitch: f32,
}

#[derive(Component)]
pub struct HudText;

#[derive(Component)]
pub struct ErrorText;

#[derive(Component)]
pub struct ModelRoot {
    pub gltf: Handle<Gltf>,
    pub path: String,
}

#[derive(Clone, Copy, PartialEq)]
pub enum FitMode {
    None,
    Height(f32),
    Max(f32),
    Length(f32),
}

#[derive(Component)]
pub struct FitPending {
    pub model: Entity,
    pub mode: FitMode,
    pub ground: bool,
    pub center: [bool; 3],
    pub frames_ready: u32,
    pub frames_waited: u32,
    pub physics: String,
}

#[derive(Component)]
pub struct FittedBounds(pub [f32; 3]);

#[derive(Clone)]
pub struct AnimReq {
    pub clip: String,
    pub looped: bool,
    pub speed: f32,
    pub fade: f32,
    pub restart: bool,
    /// Some("upper"): play on the upper body only, over whatever the legs are doing.
    pub layer: Option<String>,
    /// Layer strength 0-1 (1 = the layer fully owns the upper body).
    pub weight: f32,
}

/// The upper-body layer of a character: its share of the upper bones moves toward `target` at `rate` per second.
#[derive(Clone, Copy)]
pub struct LayerState {
    pub node: AnimationNodeIndex,
    pub share: f32,
    pub target: f32,
    pub rate: f32,
    pub looped: bool,
}

/// A layer at share s gets weight s/(1-s) against a base whose weights sum to 1 (Bevy averages by weight per bone).
fn layer_weight(share: f32) -> f32 {
    let s = share.clamp(0.0, 0.98);
    s / (1.0 - s)
}

fn find_clip(nodes: &[(String, AnimationNodeIndex)], clip: &str) -> Option<AnimationNodeIndex> {
    let want = clip.to_lowercase();
    nodes
        .iter()
        .find(|(n, _)| n.to_lowercase() == want)
        .or_else(|| nodes.iter().find(|(n, _)| n.to_lowercase().contains(&want)))
        .map(|(_, i)| *i)
}

#[derive(Component, Default)]
pub struct AnimCtl {
    pub player: Option<Entity>,
    pub ready: bool,
    pub nodes: Vec<(String, AnimationNodeIndex)>,
    pub pending: Option<AnimReq>,
    pub current: Option<AnimationNodeIndex>,
    pub current_looped: bool,
    pub stop: bool,
    /// Upper-body-only copies of every clip (empty when the model has no spine bone).
    pub upper_nodes: Vec<(String, AnimationNodeIndex)>,
    /// cf.blend_anim request: (clip, weight) pairs and speed.
    pub blend_req: Option<(Vec<(String, f32)>, f32)>,
    /// Upper-body layer request (kept apart from `pending` so a base clip and a layer can start on the same frame).
    pub layer_pending: Option<AnimReq>,
    /// cf.stop_anim(name, "upper"): fade time for the layer.
    pub layer_stop: Option<f32>,
    pub blend: Vec<AnimationNodeIndex>,
    pub layer: Option<LayerState>,
    /// Base clips fading out after a blend change: (node, weight, weight lost per second).
    pub fading: Vec<(AnimationNodeIndex, f32, f32)>,
}

/// The material owned by a primitive (so set_color / set_opacity only change this entity).
#[derive(Component)]
pub struct OwnMaterial(pub Handle<StandardMaterial>);

/// Per-instance copies of a model's materials, made the first time a script tints it.
#[derive(Component, Default)]
pub struct OwnedModelMaterials(pub Vec<Handle<StandardMaterial>>);

#[derive(Component)]
pub struct Particle {
    pub vel: Vec3,
    pub gravity: f32,
    pub life: f32,
    pub max_life: f32,
    pub spin: Vec3,
    pub floor: Option<f32>,
    pub bounce: f32,
    pub shrink: bool,
    pub fade: bool,
    pub drag: f32,
    pub base_scale: Vec3,
}

#[derive(Component)]
pub struct UiNodeId(pub String);

#[derive(Component)]
pub struct UiState(pub UiOpts);

#[derive(Component)]
pub struct RainDrop;

#[derive(Component)]
pub struct WeaponViewmodel {
    pub kick: f32,
}

#[derive(Resource, Default)]
pub struct NameIndex(pub HashMap<String, Entity>);

#[derive(Resource, Default)]
pub struct UiIndex(pub HashMap<String, Entity>);

#[derive(Resource, Default)]
pub struct SoundIndex(pub HashMap<String, Entity>);

#[derive(Resource, Default)]
pub struct SoundCache(pub HashMap<String, Handle<AudioSource>>);

/// Volume buses: every sound plays at its own volume x its bus (music or sfx) x master. Options menus change a bus with
/// cf.set_volume and every playing sound follows.
#[derive(Resource, Clone, Copy)]
pub struct AudioBuses {
    pub master: f32,
    pub music: f32,
    pub sfx: f32,
}

impl Default for AudioBuses {
    fn default() -> Self {
        Self { master: 1.0, music: 1.0, sfx: 1.0 }
    }
}

#[derive(Component, Clone, Copy)]
pub struct SoundBus {
    pub music: bool,
    pub base: f32,
}

impl SoundBus {
    /// Explicit "music"/"sfx" wins; otherwise a file named like music/theme/soundtrack goes on the music bus.
    pub fn new(bus: Option<&str>, path: &str, base: f32) -> Self {
        let music = match bus.map(|b| b.to_lowercase()) {
            Some(b) => b == "music",
            None => {
                let p = path.to_lowercase();
                p.contains("music") || p.contains("theme") || p.contains("soundtrack") || p.contains("bgm")
            }
        };
        Self { music, base: base.clamp(0.0, 4.0) }
    }
    pub fn volume(&self, b: &AudioBuses) -> f32 {
        self.base * b.master * if self.music { b.music } else { b.sfx }
    }
}

pub fn set_entity_volume(world: &mut World, e: Entity, v: f32) {
    if let Some(mut s) = world.get_mut::<AudioSink>(e) {
        s.set_volume(Volume::Linear(v));
    } else if let Some(mut s) = world.get_mut::<SpatialAudioSink>(e) {
        s.set_volume(Volume::Linear(v));
    } else if let Some(mut p) = world.get_mut::<PlaybackSettings>(e) {
        p.volume = Volume::Linear(v);
    }
}

#[derive(Resource, Default)]
pub struct ParticleCache {
    pub sphere: Option<Handle<Mesh>>,
    pub cube: Option<Handle<Mesh>>,
    pub cylinder: Option<Handle<Mesh>>,
}

#[derive(Resource, Default)]
pub struct UiEvents {
    pub clicked: HashSet<String>,
    pub hovered: HashSet<String>,
}

#[derive(Resource, Default)]
pub struct ScriptCamera {
    pub active: bool,
}

#[derive(Resource, Default)]
pub struct CursorState {
    pub locked: bool,
}

#[derive(Resource, Default)]
pub struct PendingCommands(pub Vec<LuaCommand>);

#[derive(Resource, Default)]
pub struct HitCache {
    pub map: HashMap<Entity, HitBox>,
    pub snapshot: Arc<Vec<HitBox>>,
}

#[derive(Resource, Default)]
pub struct TrackedNodes {
    pub wanted: HashSet<(String, String)>,
    pub found: HashMap<(String, String), Entity>,
    pub positions: HashMap<String, [f32; 3]>,
}

#[derive(Resource, Default)]
pub struct AnimInfo {
    pub names: HashMap<String, Vec<String>>,
    pub finished: HashSet<String>,
}

#[derive(Resource, Default)]
pub struct AnimGraphCache(pub HashMap<String, (Handle<AnimationGraph>, Vec<(String, AnimationNodeIndex)>, Vec<(String, AnimationNodeIndex)>)>);

#[derive(Resource)]
pub struct EngineSettings {
    pub three_units: bool,
    pub quit: bool,
}

#[derive(Resource, Default)]
pub struct RainState {
    pub opts: Option<RainOpts>,
    pub drops: Vec<Vec3>,
    pub mesh: Option<Handle<Mesh>>,
}

#[derive(Resource, Default)]
pub struct ErrorLog(pub Vec<String>);

#[derive(Resource)]
pub struct Rng(pub u64);

impl Rng {
    pub fn next(&mut self) -> f32 {
        let mut x = self.0;
        x ^= x << 13;
        x ^= x >> 7;
        x ^= x << 17;
        self.0 = x;
        ((x >> 40) as f32) / ((1u64 << 24) as f32)
    }
}

// ----------------------------------------------------------------------------------------------
// helpers

pub fn srgba(c: [f32; 4]) -> Color {
    Color::srgba(c[0], c[1], c[2], c[3])
}

pub fn euler_xyz(r: [f32; 3]) -> Quat {
    Quat::from_euler(EulerRot::XYZ, r[0], r[1], r[2])
}

pub fn descendants(world: &World, root: Entity) -> Vec<Entity> {
    let mut out = Vec::new();
    let mut stack = vec![root];
    while let Some(e) = stack.pop() {
        if let Some(ch) = world.get::<Children>(e) {
            for c in ch.iter() {
                let c: Entity = c.clone();
                out.push(c);
                stack.push(c);
            }
        }
    }
    out
}

fn light_scale(three: bool, kind: &str) -> f32 {
    if !three {
        return 1.0;
    }
    match kind {
        "directional" => 1.0,
        _ => 4.0 * std::f32::consts::PI,
    }
}

pub fn load_repeat_texture(asset_server: &AssetServer, path: &str, srgb: bool) -> Handle<Image> {
    asset_server.load_builder().with_settings(move |s: &mut ImageLoaderSettings| {
        s.is_srgb = srgb;
        s.sampler = ImageSampler::Descriptor(ImageSamplerDescriptor {
            address_mode_u: ImageAddressMode::Repeat,
            address_mode_v: ImageAddressMode::Repeat,
            anisotropy_clamp: 8,
            ..ImageSamplerDescriptor::linear()
        });
    }).load(path.to_string())
}

fn make_material(asset_server: &AssetServer, o: &SpawnOpts) -> StandardMaterial {
    let alpha = o.color[3] * o.opacity;
    // Additive: Bevy's AlphaMode::Add already adds linear rgb * alpha (three.js AdditiveBlending does the same).
    // Folding the opacity into the sRGB colour as well made every additive effect ~50x too dim
    // (lamp cones, muzzle flashes, tracers and beams were nearly invisible).
    let k = 1.0;
    let mut m = StandardMaterial {
        base_color: Color::srgba(o.color[0] * k, o.color[1] * k, o.color[2] * k, alpha),
        perceptual_roughness: o.roughness,
        metallic: o.metallic,
        unlit: o.unlit,
        double_sided: o.double_sided,
        cull_mode: if o.double_sided { None } else { Some(bevy::render::render_resource::Face::Back) },
        fog_enabled: o.fog,
        alpha_mode: if o.additive {
            AlphaMode::Add
        } else if alpha < 0.999 {
            AlphaMode::Blend
        } else {
            AlphaMode::Opaque
        },
        uv_transform: Affine2::from_scale(Vec2::new(o.uv_repeat[0], o.uv_repeat[1])),
        ..default()
    };
    if let Some(e) = o.emissive {
        m.emissive = Color::srgb(e[0], e[1], e[2]).to_linear() * o.emissive_strength;
    }
    if let Some(t) = &o.texture {
        m.base_color_texture = Some(load_repeat_texture(asset_server, t, true));
    }
    if let Some(t) = &o.normal_map {
        m.normal_map_texture = Some(load_repeat_texture(asset_server, t, false));
    }
    if let Some(t) = &o.ao_map {
        m.occlusion_texture = Some(load_repeat_texture(asset_server, t, false));
    }
    m
}

fn make_mesh(o: &SpawnOpts) -> Mesh {
    let mut mesh: Mesh = match o.kind.as_str() {
        "sphere" => Sphere::new(o.radius.max(0.001)).mesh().uv(24, 16),
        "cylinder" => match o.radius_top {
            Some(rt) if (rt - o.radius).abs() > 1e-4 => ConicalFrustum { radius_top: rt.max(0.0), radius_bottom: o.radius.max(0.0), height: o.height.max(0.001) }.into(),
            _ => Cylinder::new(o.radius.max(0.001), o.height.max(0.001)).into(),
        },
        "cone" => Cone { radius: o.radius.max(0.001), height: o.height.max(0.001) }.into(),
        "plane" => Rectangle::new(o.size[0].max(0.001), o.size[1].max(0.001)).into(),
        "circle" => Circle::new(o.radius.max(0.001)).mesh().resolution(40).into(),
        "ring" => Annulus::new(o.inner.max(0.0), o.radius.max(0.001)).mesh().resolution(40).into(),
        "capsule" => Capsule3d::new(o.radius.max(0.001), o.height.max(0.001)).into(),
        "octahedron" => Sphere::new(o.radius.max(0.001)).mesh().ico(0).unwrap_or_else(|_| Sphere::new(o.radius).into()),
        "line" => Cuboid::new(1.0, 1.0, 1.0).into(),
        _ => Cuboid::new(o.size[0].max(0.001), o.size[1].max(0.001), o.size[2].max(0.001)).into(),
    };
    if o.normal_map.is_some() {
        let _ = mesh.generate_tangents();
    }
    mesh
}

fn resolve_parent(world: &mut World, parent: &Option<String>) -> Option<Entity> {
    let p = parent.as_ref()?;
    if p == "camera" {
        let mut q = world.query_filtered::<Entity, With<FpsCamera>>();
        return q.iter(world).next();
    }
    world.resource::<NameIndex>().0.get(p).copied()
}

pub fn despawn_named(world: &mut World, name: &str) {
    let Some(e) = world.resource_mut::<NameIndex>().0.remove(name) else { return };
    if world.get_entity(e).is_err() {
        return;
    }
    let desc = descendants(world, e);
    let mut names = Vec::new();
    for d in &desc {
        if let Some(n) = world.get::<NamedEntity>(*d) {
            names.push(n.0.clone());
        }
    }
    {
        let mut idx = world.resource_mut::<NameIndex>();
        for n in names {
            if idx.0.get(&n).map(|x| desc.contains(x)).unwrap_or(false) {
                idx.0.remove(&n);
            }
        }
    }
    world.entity_mut(e).despawn();
}

/// The single spawn path used by scene files and cf.spawn. Returns the root entity.
pub fn spawn_object(world: &mut World, name: &str, o: &SpawnOpts) -> Entity {
    if world.resource::<NameIndex>().0.contains_key(name) {
        despawn_named(world, name);
    }
    let three = world.resource::<EngineSettings>().three_units;
    let asset_server = world.resource::<AssetServer>().clone();
    let mut tf = Transform::from_translation(Vec3::from_array(o.pos))
        .with_rotation(euler_xyz(o.rot))
        .with_scale(Vec3::from_array(o.scale));
    let vis = if o.visible { Visibility::Inherited } else { Visibility::Hidden };

    let root = match o.kind.as_str() {
        "model" => {
            let path = o.model.clone().unwrap_or_default();
            let gltf: Handle<Gltf> = asset_server.load(path.clone());
            let scene: Handle<WorldAsset> = asset_server.load(format!("{}#Scene0", path));
            let fit = if let Some(h) = o.fit_height {
                FitMode::Height(h)
            } else if let Some(m) = o.fit_max {
                FitMode::Max(m)
            } else if let Some(l) = o.fit_length {
                FitMode::Length(l)
            } else {
                FitMode::None
            };
            // Hide the model until it is measured, so a 40 m raw model never flashes on screen.
            let model = world.spawn((WorldAssetRoot(scene), Transform::default(), Visibility::Hidden)).id();
            let mut ec = world.spawn((NamedEntity(name.to_string()), tf, vis, ModelRoot { gltf, path }, AnimCtl::default()));
            ec.insert(FitPending { model, mode: fit, ground: o.ground, center: o.center, frames_ready: 0, frames_waited: 0, physics: o.physics.clone() });
            if let Some(a) = &o.anim {
                ec.insert(AnimCtl {
                    pending: Some(AnimReq { clip: a.clone(), looped: o.anim_loop, speed: o.anim_speed, fade: 0.0, restart: true, layer: None, weight: 1.0 }),
                    ..default()
                });
            }
            let id = ec.id();
            world.entity_mut(id).add_child(model);
            id
        }
        "light" => {
            let l = o.light.clone().unwrap_or_default();
            let k = light_scale(three, &l.kind);
            let color = Color::srgb(l.color[0], l.color[1], l.color[2]);
            match l.kind.as_str() {
                "spot" => world
                    .spawn((
                        NamedEntity(name.to_string()),
                        SpotLight {
                            color,
                            intensity: l.intensity * k,
                            range: l.range,
                            outer_angle: l.angle,
                            inner_angle: l.angle * (1.0 - l.penumbra.clamp(0.0, 1.0)),
                            shadow_maps_enabled: l.shadows,
                            ..default()
                        },
                        tf,
                        vis,
                    ))
                    .id(),
                "directional" => {
                    if o.rot == [0.0; 3] {
                        tf = tf.looking_at(Vec3::ZERO, Vec3::Y);
                    }
                    world
                        .spawn((
                            NamedEntity(name.to_string()),
                            DirectionalLight { color, illuminance: l.intensity * k, shadow_maps_enabled: l.shadows, ..default() },
                            shadow_cascades(world.get_resource::<ShadowDistance>().map(|d| d.0).unwrap_or(100.0)),
                            tf,
                            vis,
                        ))
                        .id()
                }
                _ => world
                    .spawn((
                        NamedEntity(name.to_string()),
                        PointLight { color, intensity: l.intensity * k, range: l.range, shadow_maps_enabled: l.shadows, ..default() },
                        tf,
                        vis,
                    ))
                    .id(),
            }
        }
        "empty" => world.spawn((NamedEntity(name.to_string()), tf, vis)).id(),
        _ => {
            let mut tf = tf;
            let mesh_h = if o.particle.is_some() && matches!(o.kind.as_str(), "sphere" | "box" | "cylinder") {
                match o.kind.as_str() {
                    "sphere" => {
                        let r = o.radius.max(0.001);
                        tf.scale *= Vec3::splat(r);
                        let existing = world.resource::<ParticleCache>().sphere.clone();
                        if let Some(h) = existing {
                            h
                        } else {
                            let h = world.resource_mut::<Assets<Mesh>>().add(Sphere::new(1.0).mesh().uv(8, 6));
                            world.resource_mut::<ParticleCache>().sphere = Some(h.clone());
                            h
                        }
                    }
                    "box" => {
                        tf.scale *= Vec3::new(o.size[0].max(0.001), o.size[1].max(0.001), o.size[2].max(0.001));
                        let existing = world.resource::<ParticleCache>().cube.clone();
                        if let Some(h) = existing {
                            h
                        } else {
                            let h = world.resource_mut::<Assets<Mesh>>().add(Cuboid::new(1.0, 1.0, 1.0));
                            world.resource_mut::<ParticleCache>().cube = Some(h.clone());
                            h
                        }
                    }
                    _ => {
                        let r = o.radius.max(0.001);
                        let hh = o.height.max(0.001);
                        tf.scale *= Vec3::new(r, hh, r);
                        let existing = world.resource::<ParticleCache>().cylinder.clone();
                        if let Some(h) = existing {
                            h
                        } else {
                            let h = world.resource_mut::<Assets<Mesh>>().add(Cylinder::new(1.0, 1.0));
                            world.resource_mut::<ParticleCache>().cylinder = Some(h.clone());
                            h
                        }
                    }
                }
            } else {
                let mesh = make_mesh(o);
                world.resource_mut::<Assets<Mesh>>().add(mesh)
            };
            let mut ec_bundle_mat: Option<Handle<StandardMaterial>> = None;
            let custom = if o.shader.as_deref() == Some("wgsl_custom") {
                let em = o.emissive.map(|e| [e[0], e[1], e[2], 1.0]).unwrap_or([0.1, 0.7, 1.0, 1.0]);
                Some(world.resource_mut::<Assets<CodeForgeMaterial>>().add(CodeForgeMaterial {
                    uniform: CodeForgeMaterialUniform {
                        base_color: Vec4::from_array(o.color),
                        emissive_color: Vec4::from_array(em),
                        rim_power: 2.5,
                        pulse_speed: 3.2,
                        grit_strength: 0.14,
                        _pad: 0.0,
                    },
                }))
            } else {
                let mat = make_material(&asset_server, o);
                ec_bundle_mat = Some(world.resource_mut::<Assets<StandardMaterial>>().add(mat));
                None
            };
            let mut ec = world.spawn((NamedEntity(name.to_string()), Mesh3d(mesh_h), tf, vis));
            if let Some(c) = custom {
                ec.insert(MeshMaterial3d(c));
            }
            if let Some(m) = ec_bundle_mat {
                ec.insert((MeshMaterial3d(m.clone()), OwnMaterial(m)));
            }
            if !o.cast_shadows || o.particle.is_some() {
                ec.insert((NotShadowCaster, NotShadowReceiver));
            }
            if let Some(p) = &o.particle {
                ec.insert(Particle {
                    vel: Vec3::from_array(p.vel),
                    gravity: p.gravity,
                    life: p.life,
                    max_life: p.life.max(0.001),
                    spin: Vec3::from_array(p.spin),
                    floor: p.floor,
                    bounce: p.bounce,
                    shrink: p.shrink,
                    fade: p.fade,
                    drag: p.drag,
                    base_scale: Vec3::from_array(o.scale),
                });
            }
            // Rapier physics for primitives (collider sized from the primitive).
            let hx = (o.size[0] * 0.5).max(0.05);
            let hy = (o.size[1] * 0.5).max(0.05);
            let hz = (o.size[2] * 0.5).max(0.05);
            let collider = match o.kind.as_str() {
                "sphere" => Some(Collider::ball(o.radius.max(0.05))),
                "cylinder" => Some(Collider::cylinder((o.height * 0.5).max(0.05), o.radius.max(0.05))),
                "capsule" => Some(Collider::capsule_y((o.height * 0.5).max(0.05), o.radius.max(0.05))),
                "box" => Some(Collider::cuboid(hx, hy, hz)),
                // Floors made from planes (they lie in XY like three.js, rotated flat): a thin slab, so crates stand on them.
                "plane" => Some(Collider::cuboid(hx, hy, 0.02)),
                "circle" => Some(Collider::cylinder(0.02, o.radius.max(0.05))),
                _ => None,
            };
            if let Some(col) = collider {
                if o.is_sensor {
                    ec.insert((col, Sensor, ActiveEvents::COLLISION_EVENTS));
                } else {
                    match o.physics.as_str() {
                        "dynamic" => {
                            ec.insert((
                                RigidBody::Dynamic,
                                col,
                                Velocity::default(),
                                Restitution::coefficient(o.restitution),
                                Friction::coefficient(o.friction),
                                GravityScale(o.gravity_scale),
                                ExternalImpulse::default(),
                                ActiveEvents::COLLISION_EVENTS,
                                AdditionalMassProperties::Mass(o.mass),
                            ));
                        }
                        "kinematic" => {
                            ec.insert((RigidBody::KinematicPositionBased, col, ActiveEvents::COLLISION_EVENTS));
                        }
                        "static" => {
                            ec.insert((RigidBody::Fixed, col, Friction::coefficient(o.friction)));
                        }
                        _ => {}
                    }
                }
            }
            ec.id()
        }
    };
    if o.hit && o.particle.is_none() && o.kind != "light" {
        world.entity_mut(root).insert(Hittable);
    }
    if let Some(d) = o.cull_distance {
        world.entity_mut(root).insert(CullDistance { dist: d, culled: false });
    }
    if let Some(p) = resolve_parent(world, &o.parent) {
        world.entity_mut(p).add_child(root);
    }
    world.resource_mut::<NameIndex>().0.insert(name.to_string(), root);
    if o.kind == "model" && !o.lods.is_empty() {
        // Each level is a child model fitted like the main one, hidden until the camera is far enough.
        let base = world.get::<FitPending>(root).map(|f| f.model);
        let mut levels = Vec::new();
        for (i, (m, d)) in o.lods.iter().enumerate() {
            let mut lo = o.clone();
            lo.model = Some(m.clone());
            lo.pos = [0.0; 3];
            lo.rot = [0.0; 3];
            lo.scale = [1.0; 3];
            lo.parent = Some(name.to_string());
            lo.lods.clear();
            lo.cull_distance = None;
            lo.physics = "none".into();
            lo.hit = false;
            lo.anim = None;
            let child = spawn_object(world, &format!("{}_lod{}", name, i + 1), &lo);
            if let Some(mut v) = world.get_mut::<Visibility>(child) {
                *v = Visibility::Hidden;
            }
            levels.push((*d, child));
        }
        if let Some(base) = base {
            world.entity_mut(root).insert(Lods { base, levels, active: 0 });
        }
    }
    root
}

/// Levels of detail of a model: `base` is the full model, `levels` are (start distance, child root).
#[derive(Component)]
pub struct Lods {
    pub base: Entity,
    pub levels: Vec<(f32, Entity)>,
    pub active: usize,
}

/// Shows one level per model by camera distance (10 checks a second). Waits until the full model is fitted.
pub fn update_lods(world: &mut World, mut tick: Local<u32>) {
    *tick = tick.wrapping_add(1);
    if *tick % 6 != 3 {
        return;
    }
    let cam = {
        let mut q = world.query_filtered::<&GlobalTransform, With<FpsCamera>>();
        match q.iter(world).next() {
            Some(c) => c.translation(),
            None => return,
        }
    };
    let mut q = world.query_filtered::<(Entity, &GlobalTransform, &Lods), Without<FitPending>>();
    let changes: Vec<(Entity, usize)> = q
        .iter(world)
        .filter_map(|(e, tf, l)| {
            let d = tf.translation().distance(cam);
            let want = l.levels.iter().take_while(|(start, _)| d >= *start).count();
            (want != l.active).then_some((e, want))
        })
        .collect();
    for (e, want) in changes {
        let (base, levels) = match world.get::<Lods>(e) {
            Some(l) => (l.base, l.levels.clone()),
            None => continue,
        };
        let show = |i: usize| if i == want { Visibility::Inherited } else { Visibility::Hidden };
        if let Some(mut v) = world.get_mut::<Visibility>(base) {
            *v = show(0);
        }
        for (i, (_, child)) in levels.iter().enumerate() {
            if let Some(mut v) = world.get_mut::<Visibility>(*child) {
                *v = show(i + 1);
            }
        }
        if let Some(mut l) = world.get_mut::<Lods>(e) {
            l.active = want;
        }
    }
}

// ----------------------------------------------------------------------------------------------
// model fitting: measure the loaded glTF, scale it to the asked size, ground it, then show it

pub fn fit_models(world: &mut World) {
    let mut q = world.query::<(Entity, &FitPending, &ModelRoot)>();
    let pending: Vec<(Entity, Entity, FitMode, bool, [bool; 3], u32, u32, String, Handle<Gltf>)> = q
        .iter(world)
        .map(|(e, f, m)| (e, f.model, f.mode, f.ground, f.center, f.frames_ready, f.frames_waited, f.physics.clone(), m.gltf.clone()))
        .collect();
    for (root, model, mode, ground, center, ready, waited, physics, gltf) in pending {
        let loaded = world.resource::<AssetServer>().is_loaded_with_dependencies(gltf.id());
        let failed = matches!(world.resource::<AssetServer>().get_load_state(gltf.id()), Some(bevy::asset::LoadState::Failed(_)));
        let desc = descendants(world, model);
        let mut boxes: Vec<(Aabb, GlobalTransform)> = Vec::new();
        let mut mesh_count = 0;
        for d in &desc {
            if world.get::<Mesh3d>(*d).is_some() {
                mesh_count += 1;
                if let (Some(a), Some(g)) = (world.get::<Aabb>(*d), world.get::<GlobalTransform>(*d)) {
                    boxes.push((*a, *g));
                }
            }
        }
        let all_measured = mesh_count > 0 && boxes.len() == mesh_count;
        if failed || waited > 900 {
            if let Some(mut v) = world.get_mut::<Visibility>(model) {
                *v = Visibility::Inherited;
            }
            world.entity_mut(root).remove::<FitPending>();
            if failed {
                let p = world.get::<ModelRoot>(root).map(|m| m.path.clone()).unwrap_or_default();
                world.resource_mut::<ErrorLog>().0.push(format!("model failed to load: {} (check the path under assets/)", p));
            }
            continue;
        }
        if !(loaded && all_measured) {
            if let Some(mut f) = world.get_mut::<FitPending>(root) {
                f.frames_waited += 1;
                f.frames_ready = 0;
            }
            continue;
        }
        if ready < 2 {
            // let transform propagation catch up so GlobalTransforms are valid
            if let Some(mut f) = world.get_mut::<FitPending>(root) {
                f.frames_ready += 1;
            }
            continue;
        }
        let model_gt = world.get::<GlobalTransform>(model).copied().unwrap_or_default();
        let inv = model_gt.affine().inverse();
        let mut mn = Vec3::splat(f32::INFINITY);
        let mut mx = Vec3::splat(f32::NEG_INFINITY);
        for (a, g) in &boxes {
            let c = Vec3::from(a.center);
            let h = Vec3::from(a.half_extents);
            for sx in [-1.0, 1.0] {
                for sy in [-1.0, 1.0] {
                    for sz in [-1.0, 1.0] {
                        let w = g.transform_point(c + h * Vec3::new(sx, sy, sz));
                        let l = inv.transform_point3(w);
                        mn = mn.min(l);
                        mx = mx.max(l);
                    }
                }
            }
        }
        let size = (mx - mn).max(Vec3::splat(1e-4));
        let s = match mode {
            FitMode::None => 1.0,
            FitMode::Height(h) => h / size.y.max(0.1),
            FitMode::Max(m) => m / size.max_element().max(0.1),
            FitMode::Length(l) => l / size.x.max(size.z).max(0.1),
        };
        let mut t = Vec3::ZERO;
        if ground {
            t.y = -mn.y * s;
        }
        let c = (mn + mx) * 0.5;
        if center[0] {
            t.x = -c.x * s;
        }
        if center[1] && !ground {
            t.y = -c.y * s;
        }
        if center[2] {
            t.z = -c.z * s;
        }
        if let Some(mut tf) = world.get_mut::<Transform>(model) {
            tf.scale = Vec3::splat(s);
            tf.translation = t;
        }
        if let Some(mut v) = world.get_mut::<Visibility>(model) {
            *v = Visibility::Inherited;
        }
        let fitted = size * s;
        if physics != "none" && !physics.is_empty() {
            let half = fitted * 0.5;
            let local_center = (mn + mx) * 0.5 * s + t;
            let col_child = world.spawn((Transform::from_translation(local_center), Collider::cuboid(half.x.max(0.05), half.y.max(0.05), half.z.max(0.05)))).id();
            world.entity_mut(root).add_child(col_child);
            match physics.as_str() {
                "dynamic" => {
                    world.entity_mut(root).insert((RigidBody::Dynamic, Velocity::default(), ExternalImpulse::default(), ActiveEvents::COLLISION_EVENTS));
                }
                "kinematic" => {
                    world.entity_mut(root).insert((RigidBody::KinematicPositionBased, ActiveEvents::COLLISION_EVENTS));
                }
                _ => {
                    world.entity_mut(root).insert(RigidBody::Fixed);
                }
            }
        }
        world.entity_mut(root).insert(FittedBounds(fitted.to_array())).remove::<FitPending>();
    }
}

// ----------------------------------------------------------------------------------------------
// animations

pub fn drive_animations(world: &mut World) {
    let mut q = world.query::<(Entity, &NamedEntity, &ModelRoot, &AnimCtl)>();
    let items: Vec<(Entity, String, String, Handle<Gltf>, Option<Entity>, bool)> =
        q.iter(world).map(|(e, n, m, a)| (e, n.0.clone(), m.path.clone(), m.gltf.clone(), a.player, a.ready)).collect();
    for (root, name, path, gltf, player, ready) in items {
        if player.is_none() {
            let desc = descendants(world, root);
            let found = desc.into_iter().find(|d| world.get::<AnimationPlayer>(*d).is_some());
            let Some(p) = found else { continue };
            // graph per model file, shared by every instance of it
            let cached = world.resource::<AnimGraphCache>().0.get(&path).cloned();
            let (graph_h, nodes, upper_nodes) = match cached {
                Some(c) => c,
                None => {
                    let Some(g) = world.resource::<Assets<Gltf>>().get(&gltf) else { continue };
                    let mut named: Vec<(String, Handle<AnimationClip>)> = g.named_animations.iter().map(|(k, v)| (k.to_string(), v.clone())).collect();
                    named.sort_by(|a, b| a.0.cmp(&b.0));
                    let (mut graph, idx) = AnimationGraph::from_clips(named.iter().map(|(_, h)| h.clone()));
                    // Upper-body layer: bones under the top spine/chest bone are mask group 0, the rest group 1. Each clip
                    // gets a second node that masks group 1, so it moves only the upper body (reload while running).
                    let mut upper_nodes = Vec::new();
                    // The player sits on the skeleton's top bone, which is animated too (hip bob, sway): include it.
                    let bones: Vec<Entity> = std::iter::once(p).chain(descendants(world, p)).filter(|d| world.get::<AnimationTargetId>(*d).is_some()).collect();
                    let is_upper_name = |n: &str| {
                        let n = n.to_lowercase();
                        n.contains("spine") || n.contains("chest") || n.contains("torso")
                    };
                    let depth = |e: Entity| {
                        let mut d = 0;
                        let mut c = e;
                        while let Some(pa) = world.get::<ChildOf>(c) {
                            d += 1;
                            c = pa.parent();
                        }
                        d
                    };
                    let upper_root = bones
                        .iter()
                        .filter(|b| world.get::<Name>(**b).map(|n| is_upper_name(n.as_str())).unwrap_or(false))
                        .min_by_key(|b| depth(**b))
                        .copied();
                    if let Some(ur) = upper_root {
                        let mut up: HashSet<Entity> = descendants(world, ur).into_iter().collect();
                        up.insert(ur);
                        for b in &bones {
                            if let Some(t) = world.get::<AnimationTargetId>(*b) {
                                graph.add_target_to_mask_group(*t, if up.contains(b) { 0 } else { 1 });
                            }
                        }
                        let groot = graph.root;
                        for (n, h) in &named {
                            upper_nodes.push((n.clone(), graph.add_clip_with_mask(h.clone(), 0b10, 1.0, groot)));
                        }
                    }
                    let gh = world.resource_mut::<Assets<AnimationGraph>>().add(graph);
                    let nodes: Vec<(String, AnimationNodeIndex)> = named.into_iter().map(|(n, _)| n).zip(idx).collect();
                    world.resource_mut::<AnimGraphCache>().0.insert(path.clone(), (gh.clone(), nodes.clone(), upper_nodes.clone()));
                    (gh, nodes, upper_nodes)
                }
            };
            world.entity_mut(p).insert((AnimationGraphHandle(graph_h), AnimationTransitions::new()));
            world.resource_mut::<AnimInfo>().names.insert(name.clone(), nodes.iter().map(|(n, _)| n.clone()).collect());
            if let Some(mut ctl) = world.get_mut::<AnimCtl>(root) {
                ctl.player = Some(p);
                ctl.nodes = nodes;
                ctl.upper_nodes = upper_nodes;
            }
            continue;
        }
        let p = player.unwrap();
        if !ready {
            if world.get::<AnimationTransitions>(p).is_some() {
                if let Some(mut ctl) = world.get_mut::<AnimCtl>(root) {
                    ctl.ready = true;
                }
            }
            continue;
        }
        let (req, stop, nodes, current, current_looped) = {
            let mut ctl = world.get_mut::<AnimCtl>(root).unwrap();
            (ctl.pending.take(), std::mem::take(&mut ctl.stop), ctl.nodes.clone(), ctl.current, ctl.current_looped)
        };
        if stop {
            if let Some(mut pl) = world.get_mut::<AnimationPlayer>(p) {
                pl.stop_all();
            }
            if let Some(mut ctl) = world.get_mut::<AnimCtl>(root) {
                ctl.current = None;
                ctl.blend.clear();
                ctl.layer = None;
                ctl.fading.clear();
            }
        }
        blend_and_layers(world, root, p, &name, &nodes);
        if let Some(r) = req {
            let want = r.clip.to_lowercase();
            let node = nodes
                .iter()
                .find(|(n, _)| n.to_lowercase() == want)
                .or_else(|| nodes.iter().find(|(n, _)| n.to_lowercase().contains(&want)))
                .map(|(_, i)| *i);
            match node {
                Some(node) => {
                    // Leaving a blend: its clips fade out over this clip's fade time.
                    if let Some(mut ctl) = world.get_mut::<AnimCtl>(root) {
                        let blend = std::mem::take(&mut ctl.blend);
                        let rate = 1.0 / r.fade.max(0.01);
                        for n in blend {
                            if n != node {
                                ctl.fading.push((n, 1.0, rate));
                            }
                        }
                    }
                    let mut entity = world.entity_mut(p);
                    let same = current == Some(node);
                    if same && !r.restart {
                        if let Some(mut pl) = entity.get_mut::<AnimationPlayer>() {
                            if let Some(a) = pl.animation_mut(node) {
                                a.set_speed(r.speed);
                                a.set_repeat(if r.looped { RepeatAnimation::Forever } else { RepeatAnimation::Never });
                            }
                        }
                    } else {
                        let (mut pl, mut tr) = match entity.get_components_mut::<(&mut AnimationPlayer, &mut AnimationTransitions)>() {
                            Ok(x) => x,
                            Err(_) => continue,
                        };
                        if same {
                            pl.stop(node);
                        }
                        let a = tr.play(&mut pl, node, Duration::from_secs_f32(r.fade.max(0.0)));
                        a.set_speed(r.speed);
                        a.set_repeat(if r.looped { RepeatAnimation::Forever } else { RepeatAnimation::Never });
                        a.replay();
                    }
                    world.resource_mut::<AnimInfo>().finished.remove(&name);
                    if let Some(mut ctl) = world.get_mut::<AnimCtl>(root) {
                        ctl.current = Some(node);
                        ctl.current_looped = r.looped;
                    }
                }
                None => {
                    let msg = format!("play_anim('{}', '{}'): no such clip; clips are {:?}", name, r.clip, nodes.iter().map(|n| n.0.clone()).collect::<Vec<_>>());
                    let mut log = world.resource_mut::<ErrorLog>();
                    if !log.0.contains(&msg) {
                        log.0.push(msg);
                    }
                }
            }
        } else if let (Some(node), false) = (current, current_looped) {
            let done = world.get::<AnimationPlayer>(p).and_then(|pl| pl.animation(node).map(|a| a.is_finished())).unwrap_or(true);
            if done {
                world.resource_mut::<AnimInfo>().finished.insert(name.clone());
            }
        }
    }
}

/// cf.blend_anim, upper-body layers and the fades between them.
fn blend_and_layers(world: &mut World, root: Entity, p: Entity, name: &str, nodes: &[(String, AnimationNodeIndex)]) {
    let dt = world.resource::<Time>().delta_secs();
    let (blend_req, layer_stop, upper_nodes, layer_req) = {
        let Some(mut ctl) = world.get_mut::<AnimCtl>(root) else { return };
        (ctl.blend_req.take(), ctl.layer_stop.take(), ctl.upper_nodes.clone(), ctl.layer_pending.take())
    };
    let mut errors: Vec<String> = Vec::new();

    if let Some((weights, speed)) = blend_req {
        let total: f32 = weights.iter().map(|(_, w)| w.max(0.0)).sum::<f32>().max(1e-4);
        let mut wanted: Vec<(AnimationNodeIndex, f32)> = Vec::new();
        for (clip, w) in &weights {
            match find_clip(nodes, clip) {
                Some(n) => wanted.push((n, w.max(0.0) / total)),
                None => errors.push(format!("blend_anim('{}'): no clip '{}'; clips are {:?}", name, clip, nodes.iter().map(|n| n.0.clone()).collect::<Vec<_>>())),
            }
        }
        if !wanted.is_empty() {
            let layer_node = world.get::<AnimCtl>(root).and_then(|c| c.layer.map(|l| l.node));
            let mut fades = Vec::new();
            if let Some(pl) = world.get::<AnimationPlayer>(p) {
                for (n, a) in pl.playing_animations() {
                    if Some(*n) != layer_node && !wanted.iter().any(|(w, _)| w == n) {
                        fades.push((*n, a.weight(), a.weight().max(0.01) / 0.2));
                    }
                }
            }
            // Forget the crossfade bookkeeping: the blend owns these clips now.
            world.entity_mut(p).insert(AnimationTransitions::new());
            if let Some(mut pl) = world.get_mut::<AnimationPlayer>(p) {
                for (n, w) in &wanted {
                    let a = if pl.is_playing_animation(*n) { pl.animation_mut(*n).unwrap() } else { pl.start(*n) };
                    a.set_weight(*w).set_speed(speed).set_repeat(RepeatAnimation::Forever);
                }
            }
            if let Some(mut ctl) = world.get_mut::<AnimCtl>(root) {
                ctl.blend = wanted.iter().map(|(n, _)| *n).collect();
                ctl.fading.retain(|(n, _, _)| !wanted.iter().any(|(w, _)| w == n));
                ctl.fading.extend(fades);
                ctl.current = None;
                ctl.current_looped = true;
            }
        }
    }

    if let Some(r) = layer_req {
        // No spine bone (guns, props): the "layer" plays on the whole model.
        let node = if upper_nodes.is_empty() { find_clip(nodes, &r.clip) } else { find_clip(&upper_nodes, &r.clip) };
        match node {
            Some(node) => {
                let old = world.get::<AnimCtl>(root).and_then(|c| c.layer);
                let start_share = old.filter(|l| l.node == node).map(|l| l.share).unwrap_or(0.0);
                if let Some(mut pl) = world.get_mut::<AnimationPlayer>(p) {
                    if let Some(o) = old.filter(|l| l.node != node) {
                        pl.stop(o.node);
                    }
                    let playing = pl.is_playing_animation(node);
                    let a = if playing && !r.restart { pl.animation_mut(node).unwrap() } else { pl.start(node) };
                    if r.restart || !playing {
                        a.replay();
                    }
                    a.set_speed(r.speed).set_repeat(if r.looped { RepeatAnimation::Forever } else { RepeatAnimation::Never });
                    let s = if r.fade <= 0.0 { r.weight } else { start_share };
                    a.set_weight(layer_weight(s));
                }
                let target = r.weight.clamp(0.0, 1.0);
                if let Some(mut ctl) = world.get_mut::<AnimCtl>(root) {
                    ctl.layer = Some(LayerState {
                        node,
                        share: if r.fade <= 0.0 { target } else { start_share },
                        target,
                        rate: 1.0 / r.fade.max(0.01),
                        looped: r.looped,
                    });
                    ctl.fading.retain(|(n, _, _)| *n != node);
                }
                world.resource_mut::<AnimInfo>().finished.remove(&format!("{}#upper", name));
            }
            None => errors.push(format!("play_anim('{}', '{}', layer): no such clip; clips are {:?}", name, r.clip, nodes.iter().map(|n| n.0.clone()).collect::<Vec<_>>())),
        }
    }

    if let Some(fade) = layer_stop {
        if let Some(mut ctl) = world.get_mut::<AnimCtl>(root) {
            if let Some(l) = ctl.layer.as_mut() {
                l.target = 0.0;
                l.rate = 1.0 / fade.max(0.01);
            }
        }
    }

    // Advance the layer and the fades.
    let (layer, fading) = match world.get::<AnimCtl>(root) {
        Some(c) => (c.layer, c.fading.clone()),
        None => return,
    };
    let mut new_layer = layer;
    let mut finished_layer = false;
    let mut kept = Vec::new();
    if let Some(mut pl) = world.get_mut::<AnimationPlayer>(p) {
        if let Some(mut l) = layer {
            if !l.looped && pl.animation(l.node).map(|a| a.is_finished()).unwrap_or(true) && l.target > 0.0 {
                // A one-shot layer (reload, throw) hands the upper body back to the base clip when it ends.
                l.target = 0.0;
                l.rate = l.rate.min(1.0 / 0.15);
                finished_layer = true;
            }
            let step = l.rate * dt;
            l.share = if l.share < l.target { (l.share + step).min(l.target) } else { (l.share - step).max(l.target) };
            if l.target <= 0.0 && l.share <= 0.0 {
                pl.stop(l.node);
                new_layer = None;
            } else {
                if let Some(a) = pl.animation_mut(l.node) {
                    a.set_weight(layer_weight(l.share));
                }
                new_layer = Some(l);
            }
        }
        for (n, w, rate) in fading {
            let nw = w - rate * dt;
            if nw <= 0.0 {
                pl.stop(n);
            } else {
                if let Some(a) = pl.animation_mut(n) {
                    a.set_weight(nw);
                }
                kept.push((n, nw, rate));
            }
        }
    }
    if let Some(mut ctl) = world.get_mut::<AnimCtl>(root) {
        ctl.layer = new_layer;
        ctl.fading = kept;
    }
    if finished_layer {
        world.resource_mut::<AnimInfo>().finished.insert(format!("{}#upper", name));
    }
    if !errors.is_empty() {
        let mut log = world.resource_mut::<ErrorLog>();
        for e in errors {
            if !log.0.contains(&e) {
                log.0.push(e);
            }
        }
    }
}

// ----------------------------------------------------------------------------------------------
// raycast boxes: one OBB per visible mesh under a Hittable root

pub fn update_hitboxes(
    mut cache: ResMut<HitCache>,
    changed: Query<
        (Entity, &Aabb, &GlobalTransform, &InheritedVisibility),
        (
            With<Mesh3d>,
            Without<RainDrop>,
            Without<Particle>,
            Or<(Changed<GlobalTransform>, Changed<Aabb>, Changed<InheritedVisibility>)>,
        ),
    >,
    parents: Query<&ChildOf>,
    named: Query<(&NamedEntity, Has<Hittable>)>,
    names: Query<&Name>,
    mut removed: RemovedComponents<Mesh3d>,
) {
    let mut dirty = false;
    for e in removed.read() {
        if cache.map.remove(&e).is_some() {
            dirty = true;
        }
    }
    for (e, aabb, gt, iv) in &changed {
        // first named ancestor (or self) decides: hittable -> root, otherwise excluded
        let mut cur = e;
        let mut root: Option<String> = None;
        loop {
            if let Ok((n, hit)) = named.get(cur) {
                if hit {
                    root = Some(n.0.clone());
                }
                break;
            }
            match parents.get(cur) {
                Ok(p) => cur = p.parent(),
                Err(_) => break,
            }
        }
        let Some(root) = root.filter(|_| iv.get()) else {
            if cache.map.remove(&e).is_some() {
                dirty = true;
            }
            continue;
        };
        let aff = gt.affine();
        let m = aff.matrix3;
        let cols = [Vec3::from(m.x_axis), Vec3::from(m.y_axis), Vec3::from(m.z_axis)];
        let h = Vec3::from(aabb.half_extents);
        let center = aff.transform_point3(Vec3::from(aabb.center));
        let mut axes = [[0.0f32; 3]; 3];
        let mut half = [0.0f32; 3];
        for i in 0..3 {
            let len = cols[i].length().max(1e-6);
            axes[i] = (cols[i] / len).to_array();
            half[i] = h[i] * len;
        }
        let part = names
            .get(e)
            .map(|n| n.as_str().to_string())
            .or_else(|_| parents.get(e).and_then(|p| names.get(p.parent()).map(|n| n.as_str().to_string())))
            .unwrap_or_default();
        cache.map.insert(e, HitBox { root, part, center: center.to_array(), axes, half });
        dirty = true;
    }
    if dirty {
        cache.snapshot = Arc::new(cache.map.values().cloned().collect());
    }
}

// ----------------------------------------------------------------------------------------------
// particles, rain, skybox follow, tracked nodes, UI clicks

pub fn update_particles(world: &mut World) {
    let dt = world.resource::<Time>().delta_secs();
    let mut q = world.query::<(Entity, &mut Particle, &mut Transform, Option<&OwnMaterial>)>();
    let mut dead = Vec::new();
    let mut fades: Vec<(Handle<StandardMaterial>, f32)> = Vec::new();
    for (e, mut p, mut tf, mat) in q.iter_mut(world) {
        p.life -= dt;
        if p.life <= 0.0 {
            dead.push(e);
            continue;
        }
        p.vel.y -= p.gravity * dt;
        if p.drag > 0.0 {
            let k = (1.0 - p.drag * dt).max(0.0);
            p.vel *= k;
        }
        tf.translation += p.vel * dt;
        if p.spin != Vec3::ZERO {
            tf.rotation = tf.rotation * Quat::from_euler(EulerRot::XYZ, p.spin.x * dt, p.spin.y * dt, p.spin.z * dt);
        }
        if let Some(f) = p.floor {
            if tf.translation.y < f {
                tf.translation.y = f;
                p.vel.y = p.vel.y.abs() * p.bounce;
                p.vel.x *= 0.7;
                p.vel.z *= 0.7;
            }
        }
        let k = (p.life / p.max_life).clamp(0.0, 1.0);
        if p.shrink {
            tf.scale = p.base_scale * k.max(0.02);
        }
        if p.fade {
            if let Some(m) = mat {
                fades.push((m.0.clone(), k));
            }
        }
    }
    {
        let mut mats = world.resource_mut::<Assets<StandardMaterial>>();
        for (h, k) in fades {
            if let Some(mut m) = mats.get_mut(&h) {
                let c = m.base_color.to_srgba();
                m.base_color = Color::srgba(c.red, c.green, c.blue, k);
                if m.alpha_mode == AlphaMode::Opaque {
                    m.alpha_mode = AlphaMode::Blend;
                }
            }
        }
    }
    for e in dead {
        let n = world.get::<NamedEntity>(e).map(|n| n.0.clone());
        if let Some(n) = n {
            let mut idx = world.resource_mut::<NameIndex>();
            if idx.0.get(&n) == Some(&e) {
                idx.0.remove(&n);
            }
        }
        if let Ok(ec) = world.get_entity_mut(e) {
            ec.despawn();
        }
    }
}

fn fill_rain_vertices(drops: &[Vec3], len: f32, positions: &mut Vec<[f32; 3]>) {
    positions.clear();
    let hw = 0.009f32;
    let hh = len * 0.5;
    for &p in drops {
        let (x, y, z) = (p.x, p.y, p.z);
        let (y0, y1) = (y - hh, y + hh);
        // Thin vertical quad along X (2 triangles) — 1 draw call for all 900 streaks!
        positions.push([x - hw, y0, z]);
        positions.push([x + hw, y0, z]);
        positions.push([x + hw, y1, z]);
        positions.push([x - hw, y0, z]);
        positions.push([x + hw, y1, z]);
        positions.push([x - hw, y1, z]);
    }
}

pub fn update_rain(
    time: Res<Time>,
    mut state: ResMut<RainState>,
    mut rng: ResMut<Rng>,
    mut meshes: ResMut<Assets<Mesh>>,
    cam: Query<&Transform, (With<FpsCamera>, Without<RainDrop>)>,
) {
    let Some(o) = state.opts.clone() else { return };
    let Some(mesh_h) = state.mesh.clone() else { return };
    let dt = time.delta_secs();
    let c = cam.single().map(|t| t.translation).unwrap_or(Vec3::ZERO);
    let respawn_area = o.area * 0.857;
    for p in &mut state.drops {
        p.y -= o.speed * dt;
        if p.y < 0.0 {
            p.x = c.x + (rng.next() - 0.5) * respawn_area;
            p.z = c.z + (rng.next() - 0.5) * respawn_area;
            p.y = o.height * 0.75 + rng.next() * o.height * 0.33;
        }
        // A drop right at the lens fills the screen as a long bright bar: keep drops 1.5 m from the camera.
        let (dx, dz) = (p.x - c.x, p.z - c.z);
        let d2 = dx * dx + dz * dz;
        if d2 < 2.25 && p.y > c.y - 3.0 {
            let d = d2.sqrt().max(0.01);
            let (nx, nz) = if d2 > 1e-6 { (dx / d, dz / d) } else { (1.0, 0.0) };
            p.x = c.x + nx * 1.5;
            p.z = c.z + nz * 1.5;
        }
    }
    if let Some(mut mesh) = meshes.get_mut(&mesh_h) {
        let mut pos = Vec::with_capacity(state.drops.len() * 6);
        fill_rain_vertices(&state.drops, o.length, &mut pos);
        mesh.insert_attribute(Mesh::ATTRIBUTE_POSITION, pos);
    }
}

pub fn set_rain(world: &mut World, opts: Option<RainOpts>) {
    let mut q = world.query_filtered::<Entity, With<RainDrop>>();
    let old: Vec<Entity> = q.iter(world).collect();
    for e in old {
        world.entity_mut(e).despawn();
    }
    {
        let mut st = world.resource_mut::<RainState>();
        st.opts = opts.clone();
        st.drops.clear();
        st.mesh = None;
    }
    let Some(o) = opts else { return };
    let mut rng = Rng(0x9E3779B97F4A7C15);
    let count = o.count.min(1200);
    let mut drops = Vec::with_capacity(count);
    for _ in 0..count {
        drops.push(Vec3::new((rng.next() - 0.5) * o.area, rng.next() * o.height, (rng.next() - 0.5) * o.area));
    }
    let mut pos = Vec::with_capacity(count * 6);
    fill_rain_vertices(&drops, o.length, &mut pos);
    let normals = vec![[0.0f32, 0.0, 1.0]; pos.len()];
    let mut mesh = Mesh::new(bevy::mesh::PrimitiveTopology::TriangleList, bevy::asset::RenderAssetUsages::MAIN_WORLD | bevy::asset::RenderAssetUsages::RENDER_WORLD);
    mesh.insert_attribute(Mesh::ATTRIBUTE_POSITION, pos);
    mesh.insert_attribute(Mesh::ATTRIBUTE_NORMAL, normals);
    let mesh_h = world.resource_mut::<Assets<Mesh>>().add(mesh);
    let mat = world.resource_mut::<Assets<StandardMaterial>>().add(StandardMaterial {
        base_color: srgba(o.color),
        unlit: true,
        cull_mode: None,
        alpha_mode: AlphaMode::Blend,
        ..default()
    });
    {
        let mut st = world.resource_mut::<RainState>();
        st.drops = drops;
        st.mesh = Some(mesh_h.clone());
    }
    world.spawn((
        RainDrop,
        Mesh3d(mesh_h),
        MeshMaterial3d(mat),
        Transform::IDENTITY,
        bevy::camera::visibility::NoFrustumCulling,
        NotShadowCaster,
        NotShadowReceiver,
    ));
}

#[derive(Resource)]
pub struct PendingSkybox {
    pub image: Option<Handle<Image>>,
    pub brightness: f32,
    /// Strength of the image-based light made from the skybox (0 = none).
    pub environment: f32,
}

impl Default for PendingSkybox {
    fn default() -> Self {
        Self { image: None, brightness: 1.0, environment: 1.0 }
    }
}

/// Skybox from a 360-degree equirectangular picture. The engine converts it to a cubemap once
/// loaded, using three.js's equirect mapping so a port looks the same.
pub fn set_skybox(world: &mut World, path: Option<String>, brightness: f32) {
    let mut cq = world.query_filtered::<Entity, With<FpsCamera>>();
    let cams: Vec<Entity> = cq.iter(world).collect();
    match path {
        None => {
            for c in cams {
                world.entity_mut(c).remove::<bevy::light::Skybox>();
            }
            world.resource_mut::<PendingSkybox>().image = None;
        }
        Some(p) => {
            let h: Handle<Image> = world.resource::<AssetServer>().load(p);
            let mut ps = world.resource_mut::<PendingSkybox>();
            ps.image = Some(h);
            ps.brightness = brightness;
        }
    }
}

pub fn build_skybox(world: &mut World) {
    let Some(h) = world.resource::<PendingSkybox>().image.clone() else { return };
    let failed = matches!(world.resource::<AssetServer>().get_load_state(h.id()), Some(bevy::asset::LoadState::Failed(_)));
    if failed {
        world.resource_mut::<PendingSkybox>().image = None;
        world.resource_mut::<ErrorLog>().0.push("skybox image failed to load (check the path under assets/)".into());
        return;
    }
    let Some(img) = world.resource::<Assets<Image>>().get(&h) else { return };
    let (w, ht) = (img.width() as usize, img.height() as usize);
    let format = img.texture_descriptor.format;
    let Some(data) = img.data.clone() else { return };
    let bpp = if w * ht > 0 { data.len() / (w * ht) } else { 0 };
    if bpp != 4 || w == 0 || ht == 0 {
        world.resource_mut::<PendingSkybox>().image = None;
        world.resource_mut::<ErrorLog>().0.push(format!("skybox: unsupported image format {:?} (use an 8-bit PNG/JPG)", format));
        return;
    }
    // Power of two: the environment-light filter needs it.
    let face = {
        let want = (w / 4).clamp(64, 1024);
        let mut p = 64usize;
        while p * 2 <= want {
            p *= 2;
        }
        p
    };
    let mut out = vec![0u8; face * face * 6 * 4];
    let tau = std::f32::consts::TAU;
    let pi = std::f32::consts::PI;
    for f in 0..6 {
        for y in 0..face {
            for x in 0..face {
                let u = 2.0 * (x as f32 + 0.5) / face as f32 - 1.0;
                let v = 2.0 * (y as f32 + 0.5) / face as f32 - 1.0;
                let d = match f {
                    0 => Vec3::new(1.0, -v, -u),
                    1 => Vec3::new(-1.0, -v, u),
                    2 => Vec3::new(u, 1.0, v),
                    3 => Vec3::new(u, -1.0, -v),
                    4 => Vec3::new(u, -v, 1.0),
                    _ => Vec3::new(-u, -v, -1.0),
                }
                .normalize();
                // three.js equirectUv: u = atan(z, x)/2pi + 0.5, v = asin(y)/pi + 0.5 (v up)
                let eu = d.z.atan2(d.x) / tau + 0.5;
                let ev = d.y.clamp(-1.0, 1.0).asin() / pi + 0.5;
                let sx = ((eu * w as f32) as usize).min(w - 1);
                let sy = (((1.0 - ev) * ht as f32) as usize).min(ht - 1);
                let si = (sy * w + sx) * 4;
                let di = ((f * face + y) * face + x) * 4;
                out[di..di + 4].copy_from_slice(&data[si..si + 4]);
            }
        }
    }
    let mut cube = Image::new(
        bevy::render::render_resource::Extent3d { width: face as u32, height: (face * 6) as u32, depth_or_array_layers: 1 },
        bevy::render::render_resource::TextureDimension::D2,
        out,
        format,
        bevy::asset::RenderAssetUsages::RENDER_WORLD,
    );
    let _ = cube.reinterpret_stacked_2d_as_array(6);
    cube.texture_view_descriptor = Some(bevy::render::render_resource::TextureViewDescriptor {
        dimension: Some(bevy::render::render_resource::TextureViewDimension::Cube),
        ..default()
    });
    let ch = world.resource_mut::<Assets<Image>>().add(cube);
    let three = world.resource::<EngineSettings>().three_units;
    let b = world.resource::<PendingSkybox>().brightness * if three { 1.0 } else { 1000.0 };
    let env = world.resource::<PendingSkybox>().environment * if three { 1.0 } else { 1000.0 };
    world.resource_mut::<PendingSkybox>().image = None;
    let mut cq = world.query_filtered::<Entity, With<FpsCamera>>();
    let cams: Vec<Entity> = cq.iter(world).collect();
    for c in cams {
        world.entity_mut(c).insert(bevy::light::Skybox { image: Some(ch.clone()), brightness: b, ..default() });
        // The sky also lights the scene and shows in glossy surfaces (wet asphalt, puddles), like three.js scene.environment.
        if env > 0.0 {
            world.entity_mut(c).insert(bevy::light::GeneratedEnvironmentMapLight {
                environment_map: ch.clone(),
                intensity: env,
                ..default()
            });
            world.entity_mut(c).insert(EnvMapFreeze { frames: 0 });
        }
    }
}

/// GeneratedEnvironmentMapLight re-filters the whole sky cubemap on the GPU EVERY frame
/// (mip chain + GGX + Lambert convolution). A sky picture never changes, so filter it once:
/// once Bevy has made the EnvironmentMapLight and filtered it for a few frames, drop the
/// generator and keep the filtered maps. This took DEADLINE from about 8 fps to the 30s+.
/// How far (metres) sun/moon shadows reach. Shorter = sharper shadows for the same map size.
#[derive(Resource, Clone, Copy)]
pub struct ShadowDistance(pub f32);

pub fn shadow_cascades(max_dist: f32) -> bevy::light::CascadeShadowConfig {
    let max_dist = max_dist.clamp(10.0, 1000.0);
    bevy::light::CascadeShadowConfigBuilder {
        num_cascades: if max_dist <= 40.0 { 2 } else if max_dist <= 120.0 { 3 } else { 4 },
        first_cascade_far_bound: (max_dist * 0.12).clamp(4.0, 12.0),
        maximum_distance: max_dist,
        ..default()
    }
    .build()
}

#[derive(Component)]
pub struct EnvMapFreeze {
    pub frames: u32,
}

pub fn freeze_environment_maps(
    mut commands: Commands,
    mut q: Query<(Entity, &mut EnvMapFreeze, Has<bevy::light::EnvironmentMapLight>)>,
) {
    for (e, mut f, ready) in &mut q {
        if !ready {
            continue;
        }
        f.frames += 1;
        if f.frames >= 8 {
            commands.entity(e).remove::<(bevy::light::GeneratedEnvironmentMapLight, EnvMapFreeze)>();
        }
    }
}

pub fn update_tracked_nodes(world: &mut World) {
    let wanted: Vec<(String, String)> = world.resource::<TrackedNodes>().wanted.iter().cloned().collect();
    for key in wanted {
        let found = world.resource::<TrackedNodes>().found.get(&key).copied().filter(|e| world.get_entity(*e).is_ok());
        let ent = match found {
            Some(e) => Some(e),
            None => {
                let root = world.resource::<NameIndex>().0.get(&key.0).copied();
                let want = key.1.to_lowercase();
                let e = root.and_then(|r| descendants(world, r).into_iter().find(|d| world.get::<Name>(*d).map(|n| n.as_str().to_lowercase().contains(&want)).unwrap_or(false)));
                if let Some(e) = e {
                    world.resource_mut::<TrackedNodes>().found.insert(key.clone(), e);
                }
                e
            }
        };
        if let Some(e) = ent {
            if let Some(g) = world.get::<GlobalTransform>(e) {
                let p = g.translation().to_array();
                world.resource_mut::<TrackedNodes>().positions.insert(format!("{}/{}", key.0, key.1), p);
            }
        }
    }
}

#[allow(deprecated)]
pub fn collect_ui_events(mut ev: ResMut<UiEvents>, q: Query<(&UiNodeId, &Interaction), Changed<Interaction>>, all: Query<(&UiNodeId, &Interaction)>) {
    for (id, i) in &q {
        if *i == Interaction::Pressed {
            ev.clicked.insert(id.0.clone());
        }
    }
    ev.hovered.clear();
    for (id, i) in &all {
        if *i != Interaction::None {
            ev.hovered.insert(id.0.clone());
        }
    }
}

// ----------------------------------------------------------------------------------------------
// UI build/update

fn val(v: Option<UiVal>) -> Val {
    match v {
        Some(UiVal::Px(p)) => Val::Px(p),
        Some(UiVal::Pct(p)) => Val::Percent(p),
        None => Val::Auto,
    }
}

fn merge_ui(dst: &mut UiOpts, src: &UiOpts) {
    macro_rules! m {
        ($($f:ident),*) => { $( if src.$f.is_some() { dst.$f = src.$f.clone(); } )* };
    }
    m!(left, top, right, bottom, width, height, translate, rotate, scale, bg, color, text, font_size, align, border_width, border_color, radius, opacity, z, visible, image, parent, padding);
}

fn ui_eq(a: &UiOpts, b: &UiOpts) -> bool {
    format!("{:?}", a) == format!("{:?}", b)
}

#[allow(deprecated)]
pub fn apply_ui(world: &mut World, id: String, opts: UiOpts) {
    let existing = world.resource::<UiIndex>().0.get(&id).copied().filter(|e| world.get_entity(*e).is_ok());
    let (entity, state) = match existing {
        Some(e) => {
            let mut st = world.get::<UiState>(e).map(|s| s.0.clone()).unwrap_or_default();
            let before = st.clone();
            merge_ui(&mut st, &opts);
            if ui_eq(&before, &st) {
                return;
            }
            (e, st)
        }
        None => {
            let mut st = UiOpts { kind: opts.kind.clone(), ..Default::default() };
            merge_ui(&mut st, &opts);
            let e = world.spawn((UiNodeId(id.clone()), Node::default())).id();
            if let Some(p) = st.parent.as_ref().and_then(|p| world.resource::<UiIndex>().0.get(p).copied()) {
                world.entity_mut(p).add_child(e);
            }
            if st.kind == "button" {
                world.entity_mut(e).insert(Interaction::default());
            }
            world.resource_mut::<UiIndex>().0.insert(id.clone(), e);
            (e, st)
        }
    };
    let op = state.opacity.unwrap_or(1.0).clamp(0.0, 1.0);
    let with_op = |c: [f32; 4]| Color::srgba(c[0], c[1], c[2], c[3] * op);
    let pad = state.padding.unwrap_or(if state.kind == "button" { 8.0 } else { 0.0 });
    let bw = state.border_width.unwrap_or(0.0);
    let node = Node {
        position_type: PositionType::Absolute,
        left: val(state.left),
        top: val(state.top),
        right: val(state.right),
        bottom: val(state.bottom),
        width: val(state.width),
        height: val(state.height),
        border: UiRect::all(Val::Px(bw)),
        padding: UiRect::all(Val::Px(pad)),
        border_radius: BorderRadius::all(Val::Px(state.radius.unwrap_or(0.0))),
        justify_content: JustifyContent::Center,
        align_items: AlignItems::Center,
        ..default()
    };
    let tr = state.translate.unwrap_or([0.0, 0.0]);
    let uit = UiTransform {
        translation: Val2::new(Val::Percent(tr[0]), Val::Percent(tr[1])),
        scale: Vec2::splat(state.scale.unwrap_or(1.0)),
        rotation: Rot2::degrees(state.rotate.unwrap_or(0.0)),
    };
    let bg = state.bg.map(with_op).unwrap_or(if state.kind == "button" { with_op([0.1, 0.12, 0.16, 0.9]) } else { Color::NONE });
    let border = state.border_color.map(with_op).unwrap_or(Color::NONE);
    let vis = if state.visible.unwrap_or(true) { Visibility::Inherited } else { Visibility::Hidden };
    let z = GlobalZIndex(state.z.unwrap_or(0));
    let asset_server = world.resource::<AssetServer>().clone();
    let mut ec = world.entity_mut(entity);
    ec.insert((node, uit, BackgroundColor(bg), BorderColor::all(border), vis, z));
    if let Some(t) = &state.text {
        let justify = match state.align.as_deref() {
            Some("left") => Justify::Left,
            Some("right") => Justify::Right,
            _ => Justify::Center,
        };
        ec.insert((
            Text::new(t.clone()),
            TextFont { font_size: FontSize::Px(state.font_size.unwrap_or(18.0)), ..default() },
            TextColor(with_op(state.color.unwrap_or([0.92, 0.94, 0.97, 1.0]))),
            TextLayout::default().with_justify(justify),
        ));
    }
    if let Some(img) = &state.image {
        let h: Handle<Image> = asset_server.load(img.clone());
        let c = state.color.unwrap_or([1.0; 4]);
        ec.insert(ImageNode::new(h).with_color(with_op(c)));
    }
    ec.insert(UiState(state));
}

pub fn remove_ui(world: &mut World, id: &str) {
    if let Some(e) = world.resource_mut::<UiIndex>().0.remove(id) {
        if let Ok(ec) = world.get_entity_mut(e) {
            ec.despawn();
        }
    }
}

// ----------------------------------------------------------------------------------------------
// materials on models (tint / opacity) – copy them per instance first

fn own_model_materials(world: &mut World, root: Entity) -> Vec<Handle<StandardMaterial>> {
    if let Some(m) = world.get::<OwnMaterial>(root) {
        return vec![m.0.clone()];
    }
    if let Some(o) = world.get::<OwnedModelMaterials>(root) {
        if !o.0.is_empty() {
            return o.0.clone();
        }
    }
    let desc = descendants(world, root);
    let mut out = Vec::new();
    for d in desc {
        let Some(h) = world.get::<MeshMaterial3d<StandardMaterial>>(d).map(|m| m.0.clone()) else { continue };
        let copy = world.resource::<Assets<StandardMaterial>>().get(&h).cloned();
        if let Some(c) = copy {
            let nh = world.resource_mut::<Assets<StandardMaterial>>().add(c);
            world.entity_mut(d).insert(MeshMaterial3d(nh.clone()));
            out.push(nh);
        }
    }
    world.entity_mut(root).insert(OwnedModelMaterials(out.clone()));
    out
}

// ----------------------------------------------------------------------------------------------
// apply Lua commands (exclusive)

pub fn apply_commands(world: &mut World) {
    let cmds = std::mem::take(&mut world.resource_mut::<PendingCommands>().0);
    for cmd in cmds {
        apply_one(world, cmd);
    }
}

fn get_named(world: &World, name: &str) -> Option<Entity> {
    world.resource::<NameIndex>().0.get(name).copied().filter(|e| world.get_entity(*e).is_ok())
}

fn log_missing(world: &mut World, what: &str, name: &str) {
    let msg = format!("{}: no entity named '{}' (spawn it first, or check the spelling)", what, name);
    let mut log = world.resource_mut::<ErrorLog>();
    if !log.0.contains(&msg) && log.0.len() < 200 {
        log.0.push(msg);
    }
}

fn apply_one(world: &mut World, cmd: LuaCommand) {
    let three = world.resource::<EngineSettings>().three_units;
    match cmd {
        LuaCommand::Log(m) => println!("{}", m),
        LuaCommand::SetHud(t) => {
            let mut q = world.query_filtered::<&mut Text, With<HudText>>();
            for mut h in q.iter_mut(world) {
                h.0 = t.clone();
            }
        }
        LuaCommand::SetPosition { entity, pos } => {
            if entity == "camera" || world.resource::<NameIndex>().0.get(&entity).is_none() && is_camera_name(world, &entity) {
                let mut q = world.query_filtered::<&mut Transform, With<FpsCamera>>();
                for mut t in q.iter_mut(world) {
                    t.translation = Vec3::from_array(pos);
                }
                return;
            }
            match get_named(world, &entity) {
                Some(e) => {
                    if let Some(mut t) = world.get_mut::<Transform>(e) {
                        t.translation = Vec3::from_array(pos);
                    }
                }
                None => log_missing(world, "set_position", &entity),
            }
        }
        LuaCommand::SetRotationY { entity, yaw } => {
            if let Some(e) = get_named(world, &entity) {
                if let Some(mut t) = world.get_mut::<Transform>(e) {
                    t.rotation = Quat::from_rotation_y(yaw);
                }
            }
        }
        LuaCommand::SetRotation { entity, rot } => match get_named(world, &entity) {
            Some(e) => {
                if let Some(mut t) = world.get_mut::<Transform>(e) {
                    t.rotation = euler_xyz(rot);
                }
            }
            None => log_missing(world, "set_rotation", &entity),
        },
        LuaCommand::SetScale { entity, scale } => {
            if let Some(e) = get_named(world, &entity) {
                if let Some(mut t) = world.get_mut::<Transform>(e) {
                    t.scale = Vec3::from_array(scale);
                }
                if let Some(mut p) = world.get_mut::<Particle>(e) {
                    p.base_scale = Vec3::from_array(scale);
                }
            }
        }
        LuaCommand::SetVisible { entity, visible } => {
            if let Some(e) = get_named(world, &entity) {
                if let Some(mut v) = world.get_mut::<Visibility>(e) {
                    *v = if visible { Visibility::Inherited } else { Visibility::Hidden };
                }
            }
        }
        LuaCommand::SetColor { entity, color } => {
            if let Some(e) = get_named(world, &entity) {
                for h in own_model_materials(world, e) {
                    if let Some(mut m) = world.resource_mut::<Assets<StandardMaterial>>().get_mut(&h) {
                        m.base_color = srgba(color);
                        if color[3] < 0.999 && m.alpha_mode == AlphaMode::Opaque {
                            m.alpha_mode = AlphaMode::Blend;
                        }
                    }
                }
            }
        }
        LuaCommand::SetEmissive { entity, color, strength } => {
            if let Some(e) = get_named(world, &entity) {
                for h in own_model_materials(world, e) {
                    if let Some(mut m) = world.resource_mut::<Assets<StandardMaterial>>().get_mut(&h) {
                        m.emissive = Color::srgb(color[0], color[1], color[2]).to_linear() * strength;
                    }
                }
            }
        }
        LuaCommand::SetOpacity { entity, opacity } => {
            if let Some(e) = get_named(world, &entity) {
                for h in own_model_materials(world, e) {
                    if let Some(mut m) = world.resource_mut::<Assets<StandardMaterial>>().get_mut(&h) {
                        let c = m.base_color.to_srgba();
                        m.base_color = Color::srgba(c.red, c.green, c.blue, opacity);
                        if m.alpha_mode == AlphaMode::Opaque && opacity < 0.999 {
                            m.alpha_mode = AlphaMode::Blend;
                        }
                    }
                }
            }
        }
        LuaCommand::SetLight { entity, intensity, color, range } => {
            let Some(e) = get_named(world, &entity) else { return log_missing(world, "set_light", &entity) };
            let col = color.map(|c| Color::srgb(c[0], c[1], c[2]));
            if let Some(mut l) = world.get_mut::<PointLight>(e) {
                if let Some(i) = intensity {
                    l.intensity = i * light_scale(three, "point");
                }
                if let Some(c) = col {
                    l.color = c;
                }
                if let Some(r) = range {
                    l.range = r;
                }
            } else if let Some(mut l) = world.get_mut::<SpotLight>(e) {
                if let Some(i) = intensity {
                    l.intensity = i * light_scale(three, "spot");
                }
                if let Some(c) = col {
                    l.color = c;
                }
                if let Some(r) = range {
                    l.range = r;
                }
            } else if let Some(mut l) = world.get_mut::<DirectionalLight>(e) {
                if let Some(i) = intensity {
                    l.illuminance = i;
                }
                if let Some(c) = col {
                    l.color = c;
                }
            }
        }
        LuaCommand::SetLine { entity, a, b, thickness } => {
            if let Some(e) = get_named(world, &entity) {
                let a = Vec3::from_array(a);
                let b = Vec3::from_array(b);
                let d = b - a;
                let len = d.length().max(1e-4);
                if let Some(mut t) = world.get_mut::<Transform>(e) {
                    t.translation = (a + b) * 0.5;
                    t.rotation = Quat::from_rotation_arc(Vec3::Z, d / len);
                    t.scale = Vec3::new(thickness, thickness, len);
                }
            }
        }
        LuaCommand::ApplyImpulse { entity, impulse } => {
            if let Some(e) = get_named(world, &entity) {
                if let Some(mut i) = world.get_mut::<ExternalImpulse>(e) {
                    i.impulse += Vec3::from_array(impulse);
                }
            }
        }
        LuaCommand::ApplyTorqueImpulse { entity, torque } => {
            if let Some(e) = get_named(world, &entity) {
                if let Some(mut i) = world.get_mut::<ExternalImpulse>(e) {
                    i.torque_impulse += Vec3::from_array(torque);
                }
            }
        }
        LuaCommand::SetAngularVelocity { entity, velocity } => {
            if let Some(e) = get_named(world, &entity) {
                if let Some(mut v) = world.get_mut::<Velocity>(e) {
                    v.angular = Vec3::from_array(velocity);
                }
            }
        }
        LuaCommand::SetVelocity { entity, velocity } => {
            if let Some(e) = get_named(world, &entity) {
                if let Some(mut v) = world.get_mut::<Velocity>(e) {
                    v.linear = Vec3::from_array(velocity);
                }
            }
        }
        LuaCommand::SpawnGlb { name, glb_path, pos, scale, physics } => {
            let o = SpawnOpts { kind: "model".into(), model: Some(glb_path), pos, scale: [scale.max(0.05); 3], physics, ..default() };
            spawn_object(world, &name, &o);
        }
        LuaCommand::Spawn { name, opts } => {
            spawn_object(world, &name, &opts);
        }
        LuaCommand::Despawn { entity } => despawn_named(world, &entity),
        LuaCommand::PlayAnim { entity, clip, looped, speed, fade, restart, layer, weight } => match get_named(world, &entity) {
            Some(e) => {
                if let Some(mut c) = world.get_mut::<AnimCtl>(e) {
                    let r = AnimReq { clip, looped, speed, fade, restart, layer, weight };
                    if r.layer.is_some() {
                        c.layer_pending = Some(r);
                    } else {
                        c.pending = Some(r);
                    }
                } else {
                    log_missing(world, "play_anim (not a model)", &entity);
                }
            }
            None => log_missing(world, "play_anim", &entity),
        },
        LuaCommand::StopAnim { entity, layer, fade } => {
            if let Some(e) = get_named(world, &entity) {
                if let Some(mut c) = world.get_mut::<AnimCtl>(e) {
                    if layer.is_some() {
                        c.layer_stop = Some(fade);
                    } else {
                        c.stop = true;
                        c.pending = None;
                    }
                }
            }
        }
        LuaCommand::SpawnController { name, pos, opts } => crate::controller::spawn_controller(world, &name, pos, &opts),
        LuaCommand::ControllerSet { name, opts } => {
            if !crate::controller::set_controller(world, &name, &opts) {
                log_missing(world, "controller_set (not a controller)", &name);
            }
        }
        LuaCommand::ControllerInput { name, mv, jump, sprint } => {
            if !crate::controller::controller_input(world, &name, Vec2::from_array(mv), jump, sprint) {
                log_missing(world, "controller_input (not a controller)", &name);
            }
        }
        LuaCommand::BlendAnim { entity, weights, speed } => match get_named(world, &entity) {
            Some(e) => {
                if let Some(mut c) = world.get_mut::<AnimCtl>(e) {
                    c.blend_req = Some((weights, speed));
                } else {
                    log_missing(world, "blend_anim (not a model)", &entity);
                }
            }
            None => log_missing(world, "blend_anim", &entity),
        },
        LuaCommand::SetNodeRotation { entity, node, rot } => {
            let key = (entity.clone(), node.clone());
            world.resource_mut::<TrackedNodes>().wanted.insert(key.clone());
            let found = world.resource::<TrackedNodes>().found.get(&key).copied();
            let target = found.or_else(|| {
                let root = get_named(world, &entity)?;
                let want = node.to_lowercase();
                descendants(world, root).into_iter().find(|d| world.get::<Name>(*d).map(|n| n.as_str().to_lowercase().contains(&want)).unwrap_or(false))
            });
            if let Some(t) = target {
                world.resource_mut::<TrackedNodes>().found.insert(key, t);
                if let Some(mut tf) = world.get_mut::<Transform>(t) {
                    tf.rotation = euler_xyz(rot);
                }
            }
        }
        LuaCommand::TrackNode { entity, node } => {
            world.resource_mut::<TrackedNodes>().wanted.insert((entity, node));
        }
        LuaCommand::SetCamera { pos, yaw, pitch, roll } => {
            world.resource_mut::<ScriptCamera>().active = true;
            let mut q = world.query::<(&mut Transform, &mut FpsCamera)>();
            for (mut t, mut c) in q.iter_mut(world) {
                t.translation = Vec3::from_array(pos);
                t.rotation = Quat::from_euler(EulerRot::YXZ, yaw, pitch, roll);
                c.yaw = yaw;
                c.pitch = pitch;
            }
        }
        LuaCommand::SetFov { degrees } => {
            let mut q = world.query_filtered::<&mut Projection, With<FpsCamera>>();
            for mut p in q.iter_mut(world) {
                if let Projection::Perspective(pp) = p.as_mut() {
                    pp.fov = degrees.clamp(5.0, 150.0).to_radians();
                }
            }
        }
        LuaCommand::SetCursorLocked(lock) => {
            world.resource_mut::<CursorState>().locked = lock;
            let mut q = world.query_filtered::<&mut CursorOptions, With<PrimaryWindow>>();
            for mut c in q.iter_mut(world) {
                c.grab_mode = if !lock {
                    CursorGrabMode::None
                } else if cfg!(windows) {
                    CursorGrabMode::Confined
                } else {
                    CursorGrabMode::Locked
                };
                c.visible = !lock;
            }
        }
        LuaCommand::Ui { id, opts } => apply_ui(world, id, *opts),
        LuaCommand::UiRemove { id } => remove_ui(world, &id),
        LuaCommand::PlaySound { wav_path, volume, speed, bus } => {
            let h = if let Some(cached) = world.resource::<SoundCache>().0.get(&wav_path).cloned() {
                cached
            } else {
                let loaded: Handle<AudioSource> = world.resource::<AssetServer>().load(wav_path.clone());
                world.resource_mut::<SoundCache>().0.insert(wav_path.clone(), loaded.clone());
                loaded
            };
            let sb = SoundBus::new(bus.as_deref(), &wav_path, volume);
            let v = sb.volume(world.resource::<AudioBuses>());
            world.spawn((AudioPlayer::new(h), PlaybackSettings { mode: PlaybackMode::Despawn, volume: Volume::Linear(v), speed: speed.max(0.05), ..default() }, sb));
        }
        LuaCommand::PlayLoop { id, wav_path, volume, speed, bus } => {
            if world.resource::<SoundIndex>().0.contains_key(&id) {
                return;
            }
            let h = if let Some(cached) = world.resource::<SoundCache>().0.get(&wav_path).cloned() {
                cached
            } else {
                let loaded: Handle<AudioSource> = world.resource::<AssetServer>().load(wav_path.clone());
                world.resource_mut::<SoundCache>().0.insert(wav_path.clone(), loaded.clone());
                loaded
            };
            let sb = SoundBus::new(bus.as_deref(), &wav_path, volume);
            let v = sb.volume(world.resource::<AudioBuses>());
            let e = world
                .spawn((AudioPlayer::new(h), PlaybackSettings { mode: PlaybackMode::Loop, volume: Volume::Linear(v), speed: speed.max(0.05), ..default() }, sb))
                .id();
            world.resource_mut::<SoundIndex>().0.insert(id, e);
        }
        LuaCommand::StopSound { id } => {
            if let Some(e) = world.resource_mut::<SoundIndex>().0.remove(&id) {
                if let Ok(ec) = world.get_entity_mut(e) {
                    ec.despawn();
                }
            }
        }
        LuaCommand::SetSoundVolume { id, volume } => {
            if let Some(e) = world.resource::<SoundIndex>().0.get(&id).copied() {
                let buses = *world.resource::<AudioBuses>();
                let v = match world.get_mut::<SoundBus>(e) {
                    Some(mut sb) => {
                        sb.base = volume.clamp(0.0, 4.0);
                        sb.volume(&buses)
                    }
                    None => volume.clamp(0.0, 4.0),
                };
                set_entity_volume(world, e, v);
            }
        }
        LuaCommand::SetBusVolume { bus, volume } => {
            {
                let mut b = world.resource_mut::<AudioBuses>();
                match bus.as_str() {
                    "master" => b.master = volume,
                    "music" => b.music = volume,
                    _ => b.sfx = volume,
                }
            }
            let buses = *world.resource::<AudioBuses>();
            let mut q = world.query::<(Entity, &SoundBus)>();
            let all: Vec<(Entity, f32)> = q.iter(world).map(|(e, sb)| (e, sb.volume(&buses))).collect();
            for (e, v) in all {
                set_entity_volume(world, e, v);
            }
        }
        LuaCommand::SetFog { color, density } => {
            let mut q = world.query_filtered::<&mut DistanceFog, With<FpsCamera>>();
            for mut f in q.iter_mut(world) {
                f.color = Color::srgb(color[0], color[1], color[2]);
                f.falloff = FogFalloff::ExponentialSquared { density };
            }
        }
        LuaCommand::SetSkyColor(c) => {
            world.insert_resource(ClearColor(Color::srgb(c[0], c[1], c[2])));
        }
        LuaCommand::SetAmbient { color, brightness } => {
            let b = if three { brightness / std::f32::consts::PI } else { brightness };
            world.insert_resource(GlobalAmbientLight { color: Color::srgb(color[0], color[1], color[2]), brightness: b, affects_lightmapped_meshes: true });
        }
        LuaCommand::SetExposure(ev) => {
            let mut q = world.query_filtered::<&mut bevy::camera::Exposure, With<FpsCamera>>();
            for mut x in q.iter_mut(world) {
                x.ev100 = ev;
            }
        }
        LuaCommand::SetBloom(v) => {
            let mut q = world.query_filtered::<Entity, With<FpsCamera>>();
            let cams: Vec<Entity> = q.iter(world).collect();
            for c in cams {
                if v <= 0.0 {
                    world.entity_mut(c).remove::<bevy::post_process::bloom::Bloom>();
                } else {
                    world.entity_mut(c).insert(bevy::post_process::bloom::Bloom { intensity: v, ..bevy::post_process::bloom::Bloom::NATURAL });
                }
            }
        }
        LuaCommand::SetGraphics(gs) => {
            world.get_resource_or_insert_with(CurrentGraphics::default).0.merge(&gs);
            apply_graphics(world);
        }
        LuaCommand::SetSkybox { path, brightness } => set_skybox(world, path, brightness),
        LuaCommand::SetRain(r) => set_rain(world, r),
        LuaCommand::SetWeaponModel { glb_path } => {
            let mut q = world.query_filtered::<Entity, With<WeaponViewmodel>>();
            let old: Vec<Entity> = q.iter(world).collect();
            for e in old {
                world.entity_mut(e).despawn();
            }
            let mut cq = world.query_filtered::<Entity, With<FpsCamera>>();
            if let Some(ce) = cq.iter(world).next() {
                let h: Handle<WorldAsset> = world.resource::<AssetServer>().load(format!("{}#Scene0", glb_path));
                let vm = world
                    .spawn((
                        WeaponViewmodel { kick: 0.0 },
                        WorldAssetRoot(h),
                        Transform::from_xyz(0.26, -0.22, -0.52).with_rotation(Quat::from_rotation_y(std::f32::consts::PI)).with_scale(Vec3::splat(0.65)),
                        Visibility::Visible,
                    ))
                    .id();
                world.entity_mut(ce).add_child(vm);
            }
        }
        LuaCommand::WeaponKick { amount } => {
            let mut q = world.query::<&mut WeaponViewmodel>();
            for mut v in q.iter_mut(world) {
                v.kick = (v.kick + amount).min(1.5);
            }
        }
        LuaCommand::Quit => world.resource_mut::<EngineSettings>().quit = true,
    }
}

fn is_camera_name(world: &mut World, name: &str) -> bool {
    let mut q = world.query_filtered::<&NamedEntity, With<FpsCamera>>();
    q.iter(world).any(|n| n.0 == name)
}

pub fn weapon_kick_recovery(time: Res<Time>, mut q: Query<(&mut Transform, &mut WeaponViewmodel)>) {
    let dt = time.delta_secs();
    for (mut t, mut vm) in &mut q {
        vm.kick = (vm.kick - dt * 6.0).max(0.0);
        t.translation = Vec3::new(0.26, -0.22, -0.52 + vm.kick * 0.14);
        t.rotation = Quat::from_euler(EulerRot::YXZ, std::f32::consts::PI, vm.kick * 0.25, 0.0);
    }
}

pub fn quit_if_asked(settings: Res<EngineSettings>, mut exit: MessageWriter<AppExit>) {
    if settings.quit {
        exit.write(AppExit::Success);
    }
}


// ---------------------------------------------------------------------------
// Graphics quality: anti-aliasing, SSAO, SSR, depth of field, motion blur, volumetric fog,
// chromatic aberration and sharpening on the game camera. Set from the scene's "graphics" block
// and at runtime with cf.set_graphics{...}.
// ---------------------------------------------------------------------------

/// The graphics settings now in force (scene block + every cf.set_graphics merged in).
#[derive(Resource, Default, Clone)]
pub struct CurrentGraphics(pub crate::scene::GraphicsSettings);

#[derive(Component)]
pub struct GraphicsFogVolume;

/// true when the scene loaded with deferred rendering (needed by screen-space reflections).
#[derive(Resource, Default)]
pub struct DeferredMode(pub bool);

pub fn apply_graphics(world: &mut World) {
    use bevy::anti_alias::{contrast_adaptive_sharpening::ContrastAdaptiveSharpening, fxaa::Fxaa, smaa::Smaa, taa::TemporalAntiAliasing};
    use bevy::core_pipeline::prepass::{DeferredPrepass, DepthPrepass, MotionVectorPrepass, NormalPrepass};
    use bevy::pbr::{ScreenSpaceAmbientOcclusion, ScreenSpaceAmbientOcclusionQualityLevel, ScreenSpaceReflections};
    use bevy::post_process::{dof::DepthOfField, effect_stack::ChromaticAberration, motion_blur::MotionBlur};

    let g = world.get_resource::<CurrentGraphics>().map(|c| c.0.resolve()).unwrap_or_else(|| crate::scene::GraphicsSettings::default().resolve());
    let deferred = world.get_resource::<DeferredMode>().map(|d| d.0).unwrap_or(false);
    let ssr = g.ssr && deferred;
    let mut aa = g.anti_aliasing.as_str();
    // SSAO, TAA and SSR need MSAA off: fall back to SMAA.
    if aa == "msaa4" && (g.ssao || ssr) {
        aa = "smaa";
    }
    let taa = aa == "taa";
    let mut q = world.query_filtered::<Entity, With<FpsCamera>>();
    let cams: Vec<Entity> = q.iter(world).collect();
    for c in cams {
        let mut e = world.entity_mut(c);
        e.remove::<(Fxaa, Smaa, TemporalAntiAliasing, ContrastAdaptiveSharpening)>();
        e.remove::<(ScreenSpaceAmbientOcclusion, ScreenSpaceReflections, DepthOfField, MotionBlur, ChromaticAberration, bevy::light::VolumetricFog)>();
        if !taa {
            e.remove::<(bevy::render::camera::TemporalJitter, bevy::render::camera::MipBias)>();
        }
        if !g.ssao {
            e.remove::<NormalPrepass>();
        }
        if !(taa || g.motion_blur > 0.0) {
            e.remove::<MotionVectorPrepass>();
        }
        if !ssr {
            e.remove::<DeferredPrepass>();
        }
        if !(g.ssao || taa || ssr || g.motion_blur > 0.0) {
            e.remove::<DepthPrepass>();
        }
        e.insert(if aa == "msaa4" { Msaa::Sample4 } else { Msaa::Off });
        match aa {
            "fxaa" => {
                e.insert(Fxaa::default());
            }
            "smaa" => {
                e.insert(Smaa::default());
            }
            "taa" => {
                e.insert(TemporalAntiAliasing::default());
            }
            _ => {}
        }
        if g.ssao {
            let quality = if g.ssao_ultra { ScreenSpaceAmbientOcclusionQualityLevel::High } else { ScreenSpaceAmbientOcclusionQualityLevel::Medium };
            e.insert(ScreenSpaceAmbientOcclusion { quality_level: quality, ..default() });
        }
        if ssr {
            e.insert(ScreenSpaceReflections::default());
        }
        if let Some([focus, fstops]) = g.depth_of_field {
            e.insert(DepthOfField { focal_distance: focus.max(0.1), aperture_f_stops: fstops.max(0.5), ..default() });
        }
        if g.motion_blur > 0.0 {
            e.insert(MotionBlur { shutter_angle: g.motion_blur, ..default() });
        }
        if g.chromatic_aberration > 0.0 {
            e.insert(ChromaticAberration { intensity: g.chromatic_aberration, ..default() });
        }
        if g.sharpening > 0.0 {
            e.insert(ContrastAdaptiveSharpening { enabled: true, sharpening_strength: g.sharpening, denoise: false });
        }
        if g.volumetric_fog > 0.0 {
            e.insert(bevy::light::VolumetricFog::default());
        }
    }
    // Volumetric fog: one big fog volume around the play area, lit by the directional lights.
    let mut fq = world.query_filtered::<Entity, With<GraphicsFogVolume>>();
    let old: Vec<Entity> = fq.iter(world).collect();
    for f in old {
        world.despawn(f);
    }
    let mut lq = world.query_filtered::<Entity, With<DirectionalLight>>();
    let lights: Vec<Entity> = lq.iter(world).collect();
    for l in lights {
        if g.volumetric_fog > 0.0 {
            world.entity_mut(l).insert(bevy::light::VolumetricLight);
        } else {
            world.entity_mut(l).remove::<bevy::light::VolumetricLight>();
        }
    }
    if g.volumetric_fog > 0.0 {
        world.spawn((
            GraphicsFogVolume,
            bevy::light::FogVolume { density_factor: g.volumetric_fog, ..default() },
            Transform::from_xyz(0.0, 15.0, 0.0).with_scale(Vec3::new(240.0, 40.0, 240.0)),
        ));
    }
}

/// Draw distance (LOD culling): the object and its children are hidden beyond `dist` from the camera.
/// Only toggles visibility the system itself changed, so cf.set_visible from scripts is kept.
#[derive(Component)]
pub struct CullDistance {
    pub dist: f32,
    pub culled: bool,
}

pub fn cull_by_distance(
    cam: Query<&GlobalTransform, With<FpsCamera>>,
    mut q: Query<(&GlobalTransform, &mut CullDistance, &mut Visibility)>,
    mut tick: Local<u32>,
) {
    // 10 checks a second at 60 fps is plenty for draw distance.
    *tick = tick.wrapping_add(1);
    if *tick % 6 != 0 {
        return;
    }
    let Some(c) = cam.iter().next() else { return };
    let cp = c.translation();
    for (tf, mut cd, mut vis) in &mut q {
        let far = tf.translation().distance_squared(cp) > cd.dist * cd.dist;
        if far && !cd.culled && *vis != Visibility::Hidden {
            *vis = Visibility::Hidden;
            cd.culled = true;
        } else if !far && cd.culled {
            *vis = Visibility::Inherited;
            cd.culled = false;
        }
    }
}
