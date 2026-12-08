//! Glue from the front door to `level-studio-rs`:
//! `GET /api/levels`, `GET /api/levels/schema`, `GET /api/levels/catalog`,
//! `GET /api/levels/sources`, `POST /api/levels/sources`, `POST /api/levels/sources/remove`,
//! `POST /api/levels/new`, `POST /api/levels/validate`, `GET /api/levels/{name}`,
//! `PUT /api/levels/{name}`, `DELETE /api/levels/{name}`, `POST /api/levels/{name}/duplicate`,
//! `POST /api/levels/{name}/export`.

use std::collections::HashMap;
use std::path::PathBuf;

use axum::body::to_bytes;
use axum::extract::Request;
use axum::response::Response;
use codeforge_web::{self as web, BodyIn, Field, Model, pyjson::PyVal};
use level_studio_rs::port;
use serde_json::{Value, json};

const SOURCE_REQ: Model = Model {
    fields: &[("folder", Field::Str(None))],
};

const DUP_REQ: Model = Model {
    fields: &[("new_name", Field::Str(None))],
};

const EXPORT_REQ: Model = Model {
    fields: &[
        ("dest_folder", Field::Str(None)),
        ("kind", Field::Str(Some("standalone"))),
    ],
};

fn active_output_dir() -> PathBuf {
    workspaces_rs::port::workspace_path(None, "output").unwrap_or_else(|_| {
        std::env::var("CODEFORGE_OUTPUT_DIR")
            .map(PathBuf::from)
            .unwrap_or_else(|_| PathBuf::from("output"))
    })
}

fn default_export_path() -> String {
    let home = std::env::var("USERPROFILE")
        .or_else(|_| std::env::var("HOME"))
        .map(PathBuf::from)
        .unwrap_or_else(|_| PathBuf::from("."));
    let od = home.join("OneDrive").join("Desktop");
    let desk = if od.is_dir() {
        od
    } else {
        home.join("Desktop")
    };
    desk.join("CodeForge Games").to_string_lossy().into_owned()
}

fn pyval_int(v: &PyVal) -> Option<i64> {
    match v {
        PyVal::Int(i) => i.to_string().parse::<i64>().ok(),
        PyVal::Bool(b) => Some(if *b { 1 } else { 0 }),
        PyVal::Str(s) => s
            .to_string_opt()
            .and_then(|st| st.trim().parse::<i64>().ok()),
        _ => None,
    }
}

pub async fn handle(route: &str, params: HashMap<String, String>, req: Request) -> Response {
    match route {
        "GET /api/levels" => web::json(&json!({
            "levels": port::list_levels_rust(),
            "templates": port::templates_json(),
            "default_export": default_export_path(),
        })),
        "GET /api/levels/schema" => web::json(&port::schema_json()),
        "GET /api/levels/catalog" => match port::asset_catalog(active_output_dir()) {
            Ok(v) => web::json(&v),
            Err(_) => web::internal_error(),
        },
        "GET /api/levels/sources" => match port::list_asset_sources() {
            Ok(srcs) => web::json(&json!({ "sources": srcs })),
            Err(_) => web::internal_error(),
        },
        "POST /api/levels/sources" => {
            let body = match web::read_body(req).await {
                Ok(b) => b,
                Err(resp) => return resp,
            };
            match SOURCE_REQ.validate(&body) {
                Ok(f) => match port::add_asset_source(f.str("folder")) {
                    Ok(srcs) => web::json(&json!({ "sources": srcs })),
                    Err(e) if e.starts_with("FileNotFoundError:") => {
                        web::detail(404, web::exc_message(&e))
                    }
                    Err(_) => web::internal_error(),
                },
                Err(resp) => resp,
            }
        }
        "POST /api/levels/sources/remove" => {
            let body = match web::read_body(req).await {
                Ok(b) => b,
                Err(resp) => return resp,
            };
            match SOURCE_REQ.validate(&body) {
                Ok(f) => match port::remove_asset_source(f.str("folder")) {
                    Ok(srcs) => web::json(&json!({ "sources": srcs })),
                    Err(_) => web::internal_error(),
                },
                Err(resp) => resp,
            }
        }
        "POST /api/levels/new" => {
            let body = match web::read_body(req).await {
                Ok(b) => b,
                Err(resp) => return resp,
            };
            let BodyIn::Json(ref v @ PyVal::Dict(_)) = body else {
                return web::detail(422, "Input should be a valid dictionary");
            };
            let Some(PyVal::Str(name_s)) = v.get("name") else {
                return web::detail(422, "Field required: name");
            };
            let Some(raw_name) = name_s.to_string_opt() else {
                return web::detail(422, "Invalid name");
            };
            let template = match v.get("template") {
                None | Some(PyVal::None) => "starter".to_string(),
                Some(PyVal::Str(s)) => s.to_string_opt().unwrap_or_else(|| "starter".to_string()),
                _ => return web::detail(422, "Invalid template"),
            };
            let theme = match v.get("theme") {
                None | Some(PyVal::None) => String::new(),
                Some(PyVal::Str(s)) => s.to_string_opt().unwrap_or_default(),
                _ => return web::detail(422, "Invalid theme"),
            };
            let rooms = match v.get("rooms") {
                None | Some(PyVal::None) => 4,
                Some(rv) => match pyval_int(rv) {
                    Some(n) => n,
                    None => return web::detail(422, "Invalid rooms"),
                },
            };
            let seed = match v.get("seed") {
                None | Some(PyVal::None) => None,
                Some(sv) => match pyval_int(sv) {
                    Some(n) => Some(n),
                    None => return web::detail(422, "Invalid seed"),
                },
            };
            if !matches!(
                template.as_str(),
                "empty" | "starter" | "auto" | "arena" | "explore"
            ) {
                return web::detail(400, &format!("Unknown template '{template}'"));
            }
            let safe_name = match port::safe_level_name(raw_name) {
                Ok(s) => s,
                Err(_) => return web::internal_error(),
            };
            if port::levels_dir_path()
                .join(format!("{safe_name}.level.json"))
                .exists()
            {
                return web::detail(409, &format!("A level named '{safe_name}' already exists"));
            }
            let cat = port::asset_catalog(active_output_dir()).ok();
            let lv = match port::new_level(template, safe_name.clone(), theme, rooms, seed, cat) {
                Ok(l) => l,
                Err(_) => return web::internal_error(),
            };
            let mut res = match port::save_level(safe_name.clone(), lv) {
                Ok(r) => r,
                Err(e) => return web::detail(400, web::exc_message(&e)),
            };
            let loaded = match port::load_level(safe_name) {
                Ok(l) => l,
                Err(_) => return web::internal_error(),
            };
            if let Some(m) = res.as_object_mut() {
                m.insert("level".into(), loaded);
            }
            web::json(&res)
        }
        "POST /api/levels/validate" => {
            let Ok(bytes) = to_bytes(req.into_body(), port::MAX_LEVEL_BYTES + 1024).await else {
                return web::detail(400, "Could not read body");
            };
            let val: Value = match serde_json::from_slice(&bytes) {
                Ok(v) => v,
                Err(e) => return web::detail(400, &e.to_string()),
            };
            let lv = match port::normalize_level(val) {
                Ok(l) => l,
                Err(e) => return web::detail(400, web::exc_message(&e)),
            };
            match port::validate_level(lv) {
                Ok(issues) => web::json(&json!({ "issues": issues })),
                Err(_) => web::internal_error(),
            }
        }
        "GET /api/levels/{name}" => {
            let name = params.get("name").cloned().unwrap_or_default();
            match port::load_level(name) {
                Ok(lv) => web::json(&lv),
                Err(e) if e.starts_with("FileNotFoundError:") => {
                    web::detail(404, web::exc_message(&e))
                }
                Err(_) => web::internal_error(),
            }
        }
        "PUT /api/levels/{name}" => {
            let name = params.get("name").cloned().unwrap_or_default();
            let Ok(bytes) = to_bytes(req.into_body(), port::MAX_LEVEL_BYTES + 1024).await else {
                return web::detail(413, "Level is larger than 8 MB");
            };
            if bytes.len() > port::MAX_LEVEL_BYTES {
                return web::detail(413, "Level is larger than 8 MB");
            }
            let val: Value = match serde_json::from_slice(&bytes) {
                Ok(v) => v,
                Err(e) => return web::detail(400, &e.to_string()),
            };
            match port::save_level(name, val) {
                Ok(res) => web::json(&res),
                Err(e) => web::detail(400, web::exc_message(&e)),
            }
        }
        "DELETE /api/levels/{name}" => {
            let name = params.get("name").cloned().unwrap_or_default();
            match port::delete_level(name) {
                Ok(res) => web::json(&res),
                Err(e) if e.starts_with("FileNotFoundError:") => {
                    web::detail(404, web::exc_message(&e))
                }
                Err(_) => web::internal_error(),
            }
        }
        "POST /api/levels/{name}/duplicate" => {
            let name = params.get("name").cloned().unwrap_or_default();
            let body = match web::read_body(req).await {
                Ok(b) => b,
                Err(resp) => return resp,
            };
            match DUP_REQ.validate(&body) {
                Ok(f) => match port::duplicate_level(name, f.str("new_name")) {
                    Ok(res) => web::json(&res),
                    Err(e) if e.starts_with("FileNotFoundError:") => {
                        web::detail(404, web::exc_message(&e))
                    }
                    Err(e) if e.starts_with("FileExistsError:") => {
                        web::detail(409, web::exc_message(&e))
                    }
                    Err(_) => web::internal_error(),
                },
                Err(resp) => resp,
            }
        }
        "POST /api/levels/{name}/export" => {
            let name = params.get("name").cloned().unwrap_or_default();
            let body = match web::read_body(req).await {
                Ok(b) => b,
                Err(resp) => return resp,
            };
            match EXPORT_REQ.validate(&body) {
                Ok(f) => {
                    let kind = f.str("kind");
                    let dest = f.str("dest_folder");
                    let out_dir = active_output_dir();
                    let res = if kind == "map" {
                        port::export_map_for_game(name, dest, out_dir)
                    } else {
                        port::export_level(name, dest, out_dir)
                    };
                    match res {
                        Ok(v) => web::json(&v),
                        Err(e) if e.starts_with("FileNotFoundError:") => {
                            web::detail(404, web::exc_message(&e))
                        }
                        Err(_) => web::internal_error(),
                    }
                }
                Err(resp) => resp,
            }
        }
        _ => web::internal_error(),
    }
}
