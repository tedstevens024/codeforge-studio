//! Built-in character controller: a capsule that walks, sprints, jumps, climbs steps and slopes and slides along walls
//! (Rapier's kinematic character controller), with a first-person or third-person camera and automatic
//! idle/walk/run/jump animation on its model.
//!
//! Lua:
//!   cf.spawn_controller("player", {mode = "third", model = "models/hero.glb", x = 0, y = 0, z = 0})
//!   cf.controller_set("player", {speed = 6, enabled = true})        -- change any option later
//!   cf.controller_input("player", {x = 0, z = 1, jump = false, sprint = false})  -- drive it from AI or a cutscene
//!   local s = cf.controller_state("player")  -- grounded, x, y, z, vx, vy, vz, yaw, pitch, speed, moving, sprinting

use crate::lua_runtime::LuaCommand;
use crate::world::{CursorState, FpsCamera, NameIndex, NamedEntity, PendingCommands};
use bevy::input::gamepad::{Gamepad, GamepadButton};
use bevy::input::mouse::AccumulatedMouseMotion;
use bevy::prelude::*;
use bevy_rapier3d::prelude::*;
use serde::Deserialize;

/// Every option is optional: spawn fills the defaults, controller_set changes only what it names.
#[derive(Deserialize, Clone, Default, Debug)]
#[serde(default)]
pub struct ControllerOpts {
    /// "fps" (camera at the eyes) or "third" (camera behind and above, the model turns to face where it walks).
    pub mode: Option<String>,
    pub height: Option<f32>,
    pub radius: Option<f32>,
    /// Eye height above the feet (fps).
    pub eye: Option<f32>,
    /// Walk speed in m/s; sprint multiplies it.
    pub speed: Option<f32>,
    pub sprint: Option<f32>,
    /// Jump take-off speed in m/s (5.5 = about 0.85 m high with gravity -18).
    pub jump: Option<f32>,
    pub gravity: Option<f32>,
    /// Highest step it walks up without jumping (m).
    pub step: Option<f32>,
    /// Steepest slope it can climb (degrees).
    pub slope: Option<f32>,
    /// false: the controller does not move the camera (the game's own camera code does).
    pub camera: Option<bool>,
    pub camera_distance: Option<f32>,
    /// Third-person look-at height above the feet.
    pub camera_height: Option<f32>,
    /// Mouse look speed (radians per pixel).
    pub sensitivity: Option<f32>,
    pub invert_y: Option<bool>,
    /// false: ignore keyboard/mouse/gamepad (use controller_input from Lua).
    pub input: Option<bool>,
    pub enabled: Option<bool>,
    /// Character model (third person) and its animation clip names.
    pub model: Option<String>,
    /// Extra turn of the model in radians (default pi: glTF models face +Z).
    pub model_yaw: Option<f32>,
    pub anims: Option<ControllerAnims>,
    pub yaw: Option<f32>,
}

#[derive(Deserialize, Clone, Default, Debug)]
#[serde(default)]
pub struct ControllerAnims {
    pub idle: Option<String>,
    pub walk: Option<String>,
    pub run: Option<String>,
    pub jump: Option<String>,
}

#[derive(Component, Clone, Debug)]
pub struct CharController {
    pub third: bool,
    pub height: f32,
    pub radius: f32,
    pub eye: f32,
    pub speed: f32,
    pub sprint: f32,
    pub jump: f32,
    pub gravity: f32,
    pub camera: bool,
    pub cam_dist: f32,
    pub cam_height: f32,
    pub sens: f32,
    pub invert_y: bool,
    pub input: bool,
    pub enabled: bool,
    pub model_yaw: f32,
    pub anims: ControllerAnims,
    pub model_name: Option<String>,
    // live state
    pub yaw: f32,
    pub pitch: f32,
    pub body_yaw: f32,
    pub vel: Vec3,
    pub grounded: bool,
    pub sprinting: bool,
    pub lua_move: Option<(Vec2, bool, bool)>,
    pub anim_state: String,
    pub last_blend: f32,
}

impl CharController {
    pub fn new(o: &ControllerOpts) -> Self {
        let height = o.height.unwrap_or(1.8).clamp(0.4, 6.0);
        let mut c = Self {
            third: false,
            height,
            radius: o.radius.unwrap_or(0.35).clamp(0.1, height * 0.5 - 0.01),
            eye: o.eye.unwrap_or(height - 0.12),
            speed: 4.5,
            sprint: 1.6,
            jump: 5.5,
            gravity: -18.0,
            camera: true,
            cam_dist: 4.0,
            cam_height: height * 0.9,
            sens: 0.0025,
            invert_y: false,
            input: true,
            enabled: true,
            model_yaw: 0.0,
            anims: ControllerAnims::default(),
            model_name: None,
            yaw: 0.0,
            pitch: -0.1,
            body_yaw: 0.0,
            vel: Vec3::ZERO,
            grounded: false,
            sprinting: false,
            lua_move: None,
            anim_state: String::new(),
            last_blend: -1.0,
        };
        c.apply(o);
        c.body_yaw = c.yaw;
        c
    }

    pub fn apply(&mut self, o: &ControllerOpts) {
        if let Some(m) = &o.mode {
            self.third = matches!(m.to_lowercase().as_str(), "third" | "third_person" | "tps");
        }
        macro_rules! set {
            ($f:ident, $v:expr) => {
                if let Some(v) = $v {
                    self.$f = v;
                }
            };
        }
        set!(eye, o.eye);
        set!(speed, o.speed.map(|v| v.max(0.0)));
        set!(sprint, o.sprint.map(|v| v.max(1.0)));
        set!(jump, o.jump.map(|v| v.max(0.0)));
        set!(gravity, o.gravity);
        set!(camera, o.camera);
        set!(cam_dist, o.camera_distance.map(|v| v.clamp(0.5, 30.0)));
        set!(cam_height, o.camera_height);
        set!(sens, o.sensitivity);
        set!(invert_y, o.invert_y);
        set!(input, o.input);
        set!(enabled, o.enabled);
        set!(model_yaw, o.model_yaw);
        set!(yaw, o.yaw);
        if let Some(a) = &o.anims {
            self.anims = a.clone();
            self.anim_state.clear();
        }
    }
}

fn rapier_controller(o: &ControllerOpts) -> KinematicCharacterController {
    KinematicCharacterController {
        offset: CharacterLength::Absolute(0.02),
        slide: true,
        autostep: Some(CharacterAutostep {
            max_height: CharacterLength::Absolute(o.step.unwrap_or(0.35).clamp(0.0, 1.5)),
            min_width: CharacterLength::Absolute(0.15),
            include_dynamic_bodies: false,
        }),
        max_slope_climb_angle: o.slope.unwrap_or(45.0).clamp(0.0, 89.0).to_radians(),
        min_slope_slide_angle: (o.slope.unwrap_or(45.0) + 5.0).clamp(0.0, 89.0).to_radians(),
        snap_to_ground: Some(CharacterLength::Absolute(0.3)),
        apply_impulse_to_dynamic_bodies: true,
        ..default()
    }
}

/// cf.spawn_controller: the capsule root is the named entity; its feet are at the given position.
pub fn spawn_controller(world: &mut World, name: &str, pos: [f32; 3], o: &ControllerOpts) {
    if let Some(old) = world.resource::<NameIndex>().0.get(name).copied() {
        if let Ok(e) = world.get_entity_mut(old) {
            e.despawn();
        }
    }
    let mut c = CharController::new(o);
    let half = (c.height * 0.5 - c.radius).max(0.01);
    let center = Vec3::new(pos[0], pos[1] + c.height * 0.5, pos[2]);
    let model_name = o.model.as_ref().map(|_| format!("{}_model", name));
    c.model_name = model_name.clone();
    let e = world
        .spawn((
            NamedEntity(name.to_string()),
            Transform::from_translation(center).with_rotation(Quat::from_rotation_y(c.yaw)),
            Visibility::Inherited,
            RigidBody::KinematicPositionBased,
            Collider::capsule_y(half, c.radius),
            rapier_controller(o),
            c,
        ))
        .id();
    world.resource_mut::<NameIndex>().0.insert(name.to_string(), e);
    if let (Some(model), Some(mn)) = (&o.model, model_name) {
        let mut so = crate::lua_runtime::SpawnOpts::default();
        so.kind = "model".into();
        so.model = Some(model.clone());
        so.fit_height = Some(o.height.unwrap_or(1.8));
        so.ground = true;
        so.parent = Some(name.to_string());
        so.pos = [0.0, -o.height.unwrap_or(1.8) * 0.5, 0.0];
        // glTF characters face +Z; the controller walks toward -Z, so turn the model around unless told otherwise.
        so.rot = [0.0, o.model_yaw.unwrap_or(std::f32::consts::PI), 0.0];
        so.visible = true;
        so.hit = false;
        world.resource_mut::<PendingCommands>().0.push(LuaCommand::Spawn { name: mn, opts: Box::new(so) });
    }
}

pub fn set_controller(world: &mut World, name: &str, o: &ControllerOpts) -> bool {
    let Some(e) = world.resource::<NameIndex>().0.get(name).copied() else { return false };
    let Some(mut c) = world.get_mut::<CharController>(e) else { return false };
    c.apply(o);
    if o.step.is_some() || o.slope.is_some() {
        world.entity_mut(e).insert(rapier_controller(o));
    }
    true
}

pub fn controller_input(world: &mut World, name: &str, mv: Vec2, jump: bool, sprint: bool) -> bool {
    let Some(e) = world.resource::<NameIndex>().0.get(name).copied() else { return false };
    let Some(mut c) = world.get_mut::<CharController>(e) else { return false };
    c.lua_move = Some((mv, jump, sprint));
    true
}

fn pad_pressed(p: &Gamepad, b: GamepadButton) -> bool {
    p.pressed(b)
}

/// Input, gravity, jump and camera for every controller. Runs before physics; Rapier moves the capsule.
#[allow(clippy::too_many_arguments)]
pub fn update_controllers(
    time: Res<Time>,
    keys: Res<ButtonInput<KeyCode>>,
    mouse_btns: Res<ButtonInput<MouseButton>>,
    motion: Res<AccumulatedMouseMotion>,
    cursor: Res<CursorState>,
    pads: Query<&Gamepad>,
    rapier: ReadRapierContext,
    mut q: Query<(Entity, &mut Transform, &mut CharController, &mut KinematicCharacterController, Option<&KinematicCharacterControllerOutput>), Without<FpsCamera>>,
    mut cam_q: Query<(&mut Transform, &mut FpsCamera)>,
    mut pending: ResMut<PendingCommands>,
) {
    let dt = time.delta_secs().min(0.05);
    if dt <= 0.0 {
        return;
    }
    let pad = pads.iter().next();
    for (e, mut tf, mut c, mut kcc, out) in &mut q {
        if let Some(o) = out {
            c.grounded = o.grounded;
            if dt > 0.0 {
                let v = o.effective_translation / dt;
                c.vel.x = v.x;
                c.vel.z = v.z;
                if o.grounded && c.vel.y < 0.0 {
                    c.vel.y = 0.0;
                }
            }
        }
        if !c.enabled {
            kcc.translation = None;
            continue;
        }
        // ---- look ----
        let mut look = Vec2::ZERO;
        if c.input {
            if cursor.locked || mouse_btns.pressed(MouseButton::Right) {
                look += motion.delta * c.sens;
            }
            if let Some(p) = pad {
                let r = p.right_stick();
                if r.length() > 0.15 {
                    look += Vec2::new(r.x, -r.y) * 2.6 * dt;
                }
            }
        }
        let inv = if c.invert_y { -1.0 } else { 1.0 };
        c.yaw -= look.x;
        c.pitch = (c.pitch - look.y * inv).clamp(-1.45, 1.45);
        // ---- move ----
        let (mut mv, mut jump, mut sprint) = (Vec2::ZERO, false, false);
        if c.input {
            if keys.pressed(KeyCode::KeyW) || keys.pressed(KeyCode::ArrowUp) {
                mv.y += 1.0;
            }
            if keys.pressed(KeyCode::KeyS) || keys.pressed(KeyCode::ArrowDown) {
                mv.y -= 1.0;
            }
            if keys.pressed(KeyCode::KeyD) || keys.pressed(KeyCode::ArrowRight) {
                mv.x += 1.0;
            }
            if keys.pressed(KeyCode::KeyA) || keys.pressed(KeyCode::ArrowLeft) {
                mv.x -= 1.0;
            }
            jump = keys.just_pressed(KeyCode::Space);
            sprint = keys.pressed(KeyCode::ShiftLeft) || keys.pressed(KeyCode::ShiftRight);
            if let Some(p) = pad {
                let l = p.left_stick();
                if l.length() > 0.15 {
                    mv += l;
                }
                jump |= p.just_pressed(GamepadButton::South);
                sprint |= pad_pressed(p, GamepadButton::LeftThumb) || pad_pressed(p, GamepadButton::LeftTrigger2);
            }
        }
        if let Some((m, j, s)) = c.lua_move.take() {
            mv += m;
            jump |= j;
            sprint |= s;
        }
        if mv.length() > 1.0 {
            mv = mv.normalize();
        }
        let fwd = Vec3::new(-c.yaw.sin(), 0.0, -c.yaw.cos());
        let right = Vec3::new(c.yaw.cos(), 0.0, -c.yaw.sin());
        let wish = fwd * mv.y + right * mv.x;
        c.sprinting = sprint && mv.y > 0.1;
        let speed = c.speed * if c.sprinting { c.sprint } else { 1.0 };
        if c.grounded && jump && c.jump > 0.0 {
            c.vel.y = c.jump;
            c.grounded = false;
        }
        c.vel.y += c.gravity * dt;
        if c.grounded && c.vel.y < 0.0 {
            c.vel.y = -2.0; // keeps it pressed onto slopes and down steps
        }
        kcc.translation = Some(wish * speed * dt + Vec3::Y * c.vel.y * dt);
        // ---- facing ----
        if c.third {
            if wish.length_squared() > 0.01 {
                let target = (-wish.x).atan2(-wish.z);
                let mut d = target - c.body_yaw;
                while d > std::f32::consts::PI {
                    d -= std::f32::consts::TAU;
                }
                while d < -std::f32::consts::PI {
                    d += std::f32::consts::TAU;
                }
                c.body_yaw += d * (12.0 * dt).min(1.0);
            }
        } else {
            c.body_yaw = c.yaw;
        }
        tf.rotation = Quat::from_rotation_y(c.body_yaw);
        // ---- camera ----
        if c.camera {
            let feet = tf.translation - Vec3::Y * c.height * 0.5;
            for (mut ct, mut cam) in &mut cam_q {
                cam.yaw = c.yaw;
                cam.pitch = c.pitch;
                let rot = Quat::from_euler(EulerRot::YXZ, c.yaw, c.pitch, 0.0);
                if c.third {
                    let target = feet + Vec3::Y * c.cam_height;
                    let back = rot * Vec3::Z;
                    let mut dist = c.cam_dist;
                    if let Ok(ctx) = rapier.single() {
                        if let Some((_, toi)) = ctx.cast_ray(target, back, c.cam_dist, true, QueryFilter::new().exclude_rigid_body(e).exclude_sensors()) {
                            dist = (toi - 0.2).max(0.3);
                        }
                    }
                    ct.translation = target + back * dist;
                } else {
                    ct.translation = feet + Vec3::Y * c.eye;
                }
                ct.rotation = rot;
            }
        }
        // ---- animation ----
        if let Some(model) = c.model_name.clone() {
            let hspeed = Vec2::new(c.vel.x, c.vel.z).length();
            let a = c.anims.clone();
            let air = !c.grounded && c.vel.y.abs() > 1.0;
            if air && a.jump.is_some() {
                if c.anim_state != "jump" {
                    c.anim_state = "jump".into();
                    pending.0.push(LuaCommand::PlayAnim { entity: model, clip: a.jump.unwrap(), looped: false, speed: 1.0, fade: 0.12, restart: true, layer: None, weight: 1.0 });
                }
            } else if hspeed < 0.3 {
                if c.anim_state != "idle" {
                    c.anim_state = "idle".into();
                    c.last_blend = -1.0;
                    if let Some(idle) = a.idle {
                        pending.0.push(LuaCommand::PlayAnim { entity: model, clip: idle, looped: true, speed: 1.0, fade: 0.2, restart: false, layer: None, weight: 1.0 });
                    }
                }
            } else {
                // Walk -> run blend by speed, so the feet match the ground speed between the two.
                let run_w = ((hspeed - c.speed) / (c.speed * (c.sprint - 1.0)).max(0.1)).clamp(0.0, 1.0);
                let walk_rate = (hspeed / c.speed.max(0.1)).clamp(0.6, 1.6);
                if c.anim_state != "move" {
                    c.anim_state = "move".into();
                    c.last_blend = -1.0;
                }
                if (run_w - c.last_blend).abs() > 0.04 {
                    c.last_blend = run_w;
                    let mut w = Vec::new();
                    if let Some(walk) = a.walk.clone() {
                        w.push((walk, 1.0 - run_w));
                    }
                    if let Some(run) = a.run.clone() {
                        w.push((run, if a.walk.is_some() { run_w } else { 1.0 }));
                    }
                    if !w.is_empty() {
                        pending.0.push(LuaCommand::BlendAnim { entity: model, weights: w, speed: if run_w > 0.5 { 1.0 } else { walk_rate } });
                    }
                }
            }
        }
    }
}

/// Snapshot for cf.controller_state.
#[derive(Clone, Copy, Debug, Default)]
pub struct ControllerInfo {
    pub pos: [f32; 3],
    pub vel: [f32; 3],
    pub yaw: f32,
    pub pitch: f32,
    pub grounded: bool,
    pub sprinting: bool,
}

pub fn controller_info(tf: &Transform, c: &CharController) -> ControllerInfo {
    let feet = tf.translation - Vec3::Y * c.height * 0.5;
    ControllerInfo {
        pos: feet.to_array(),
        vel: c.vel.to_array(),
        yaw: c.yaw,
        pitch: c.pitch,
        grounded: c.grounded,
        sprinting: c.sprinting,
    }
}
