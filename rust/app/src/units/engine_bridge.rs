//! Glue from the front door to `engine-bridge-rs` (16 `/api/engine/*` routes).

use std::collections::HashMap;
use std::path::PathBuf;

use axum::extract::Request;
use axum::response::Response;
use codeforge_web::{self as web, BodyIn, Field, Model, pyjson::PyVal};
use engine_bridge_rs::port;
use serde_json::{Value, json};

const SCENE_SAVE: Model = Model {
    fields: &[("name", Field::Str(None)), ("data", Field::OptDict)],
};

const FILE_SAVE: Model = Model {
    fields: &[("name", Field::Str(None)), ("code", Field::Str(None))],
};

const EXPORT_REQ: Model = Model {
    fields: &[
        ("scene_name", Field::Str(Some("default_scene.json"))),
        ("game_name", Field::Str(Some(""))),
    ],
};

fn active_output_dir() -> PathBuf {
    workspaces_rs::port::workspace_path(None, "output").unwrap_or_else(|_| {
        std::env::var("CODEFORGE_OUTPUT_DIR")
            .map(PathBuf::from)
            .unwrap_or_else(|_| PathBuf::from("output"))
    })
}

fn base_dir() -> PathBuf {
    std::env::var("CODEFORGE_BASE_DIR")
        .ok()
        .filter(|s| !s.trim().is_empty())
        .map(PathBuf::from)
        .unwrap_or_else(|| std::env::current_dir().unwrap_or_else(|_| PathBuf::from(".")))
}

pub async fn handle(route: &str, params: HashMap<String, String>, req: Request) -> Response {
    match route {
        "GET /api/engine/status" => match port::engine_status() {
            Ok(v) => web::json(&v),
            Err(_) => web::internal_error(),
        },
        "GET /api/engine/scene/{name}" => {
            let name = params.get("name").cloned().unwrap_or_default();
            match port::load_scene(name) {
                Ok(v) => web::json(&v),
                Err(e) if e.starts_with("FileNotFoundError:") => {
                    web::detail(404, web::exc_message(&e))
                }
                Err(_) => web::internal_error(),
            }
        }
        "POST /api/engine/scene/save" => {
            let body = match web::read_body(req).await {
                Ok(b) => b,
                Err(resp) => return resp,
            };
            match SCENE_SAVE.validate(&body) {
                Ok(f) => {
                    let data = f.opt_value("data").unwrap_or_else(|| json!({}));
                    match port::save_scene(f.str("name"), data) {
                        Ok(v) => web::json(&v),
                        Err(_) => web::internal_error(),
                    }
                }
                Err(resp) => resp,
            }
        }
        "POST /api/engine/scene/add-asset" => {
            let body = match web::read_body(req).await {
                Ok(b) => b,
                Err(resp) => return resp,
            };
            let BodyIn::Json(ref v @ PyVal::Dict(_)) = body else {
                return web::detail(422, "Input should be a valid dictionary");
            };
            let scene_name = match v.get("scene_name") {
                None | Some(PyVal::None) => "default_scene.json".to_string(),
                Some(PyVal::Str(s)) => s
                    .to_string_opt()
                    .unwrap_or_else(|| "default_scene.json".to_string()),
                _ => return web::detail(422, "Invalid scene_name"),
            };
            let Some(PyVal::Str(aid_s)) = v.get("asset_id") else {
                return web::detail(422, "Field required: asset_id");
            };
            let Some(asset_id) = aid_s.to_string_opt() else {
                return web::detail(422, "Invalid asset_id");
            };
            let physics = match v.get("physics") {
                None | Some(PyVal::None) => "dynamic".to_string(),
                Some(PyVal::Str(s)) => s.to_string_opt().unwrap_or_else(|| "dynamic".to_string()),
                _ => "dynamic".to_string(),
            };
            let pos = match v.get("position") {
                Some(PyVal::List(items)) => Some(
                    items
                        .iter()
                        .filter_map(|x| x.to_json().and_then(|j| j.as_f64()))
                        .collect(),
                ),
                _ => None,
            };
            match port::add_asset_to_scene(
                scene_name,
                asset_id,
                pos,
                physics,
                Some(active_output_dir()),
            ) {
                Ok(res) => web::json(&res),
                Err(e) => web::detail(400, web::exc_message(&e)),
            }
        }
        "GET /api/engine/lua/{name}" => {
            let name = params.get("name").cloned().unwrap_or_default();
            match port::read_lua_script(name.clone()) {
                Ok(code) => web::json(&json!({ "name": name, "code": code })),
                Err(e) if e.starts_with("FileNotFoundError:") => {
                    web::detail(404, web::exc_message(&e))
                }
                Err(_) => web::internal_error(),
            }
        }
        "POST /api/engine/lua/save" => {
            let body = match web::read_body(req).await {
                Ok(b) => b,
                Err(resp) => return resp,
            };
            match FILE_SAVE.validate(&body) {
                Ok(f) => match port::save_lua_script(f.str("name"), f.str("code"), false) {
                    Ok(v) => web::json(&v),
                    Err(_) => web::internal_error(),
                },
                Err(resp) => resp,
            }
        }
        "GET /api/engine/wgsl/{name}" => {
            let name = params.get("name").cloned().unwrap_or_default();
            match port::read_wgsl_shader(name.clone()) {
                Ok(code) => web::json(&json!({ "name": name, "code": code })),
                Err(e) if e.starts_with("FileNotFoundError:") => {
                    web::detail(404, web::exc_message(&e))
                }
                Err(_) => web::internal_error(),
            }
        }
        "POST /api/engine/wgsl/save" => {
            let body = match web::read_body(req).await {
                Ok(b) => b,
                Err(resp) => return resp,
            };
            match FILE_SAVE.validate(&body) {
                Ok(f) => match port::save_wgsl_shader(f.str("name"), f.str("code")) {
                    Ok(v) => web::json(&v),
                    Err(_) => web::internal_error(),
                },
                Err(resp) => resp,
            }
        }
        "GET /api/engine/update-status" => match port::get_update_status() {
            Ok(v) => web::json(&v),
            Err(_) => web::internal_error(),
        },
        "POST /api/engine/updater-prefs" => {
            let body = match web::read_body(req).await {
                Ok(b) => b,
                Err(resp) => return resp,
            };
            let (ac, ar) = match body {
                BodyIn::Json(ref v @ PyVal::Dict(_)) => (
                    v.get("auto_check").and_then(|x| match x {
                        PyVal::Bool(b) => Some(*b),
                        _ => None,
                    }),
                    v.get("auto_rebuild").and_then(|x| match x {
                        PyVal::Bool(b) => Some(*b),
                        _ => None,
                    }),
                ),
                _ => (None, None),
            };
            match port::save_updater_prefs(ac, ar) {
                Ok(v) => web::json(&v),
                Err(_) => web::internal_error(),
            }
        }
        "GET /api/engine/prefabs" => match port::list_prefabs() {
            Ok(v) => web::json(&json!({ "prefabs": v })),
            Err(_) => web::internal_error(),
        },
        "GET /api/engine/prefab/{name}" => {
            let name = params.get("name").cloned().unwrap_or_default();
            match port::load_prefab(name) {
                Ok(v) => web::json(&v),
                Err(e) if e.starts_with("FileNotFoundError:") => {
                    web::detail(404, web::exc_message(&e))
                }
                Err(_) => web::internal_error(),
            }
        }
        "POST /api/engine/prefab/save" => {
            let body = match web::read_body(req).await {
                Ok(b) => b,
                Err(resp) => return resp,
            };
            let BodyIn::Json(ref v @ PyVal::Dict(_)) = body else {
                return web::detail(422, "Input should be a valid dictionary");
            };
            let Some(PyVal::Str(ns)) = v.get("name") else {
                return web::detail(422, "Field required: name");
            };
            let Some(name) = ns.to_string_opt() else {
                return web::detail(422, "Invalid name");
            };
            let entities: Vec<Value> = match v.get("entities") {
                Some(PyVal::List(items)) => items.iter().filter_map(|x| x.to_json()).collect(),
                _ => Vec::new(),
            };
            match port::save_prefab(name, entities) {
                Ok(v) => web::json(&v),
                Err(_) => web::internal_error(),
            }
        }
        "GET /api/engine/assets3d" => {
            match port::list_spawnable_3d_assets(Some(active_output_dir()), 80) {
                Ok(assets) => web::json(&json!({ "assets": assets })),
                Err(_) => web::internal_error(),
            }
        }
        "POST /api/engine/export-game" => {
            let body = match web::read_body(req).await {
                Ok(b) => b,
                Err(resp) => return resp,
            };
            match EXPORT_REQ.validate(&body) {
                Ok(f) => match port::export_standalone_game(
                    f.str("scene_name"),
                    f.str("game_name"),
                    None,
                ) {
                    Ok(v) => web::json(&v),
                    Err(e) => web::detail(400, web::exc_message(&e)),
                },
                Err(resp) => resp,
            }
        }
        "POST /api/engine/export-web" => {
            let body = match web::read_body(req).await {
                Ok(b) => b,
                Err(resp) => return resp,
            };
            match EXPORT_REQ.validate(&body) {
                Ok(f) => {
                    match port::export_web_game(f.str("scene_name"), f.str("game_name"), None) {
                        Ok(mut v) => {
                            if let Some(exp_str) = v.get("export_dir").and_then(|x| x.as_str()) {
                                let exp = PathBuf::from(exp_str);
                                let exports = base_dir().join("exports");
                                if let (Ok(ec), Ok(ex)) =
                                    (std::fs::canonicalize(&exp), std::fs::canonicalize(&exports))
                                    && ec.parent() == Some(ex.as_path())
                                    && let Some(ename) = ec.file_name().and_then(|s| s.to_str())
                                {
                                    v["play_url"] =
                                        Value::from(format!("/play-web/{ename}/index.html"));
                                }
                            }
                            web::json(&v)
                        }
                        Err(e) => web::detail(400, web::exc_message(&e)),
                    }
                }
                Err(resp) => resp,
            }
        }
        _ => web::internal_error(),
    }
}
