//! Glue from the front door to `studio-kit-rs` (13 `/api/kit/*` routes).

use std::collections::HashMap;

use axum::extract::Request;
use axum::response::Response;
use codeforge_web::{self as web, BodyIn, Field, Model, pyjson::PyVal};
use serde_json::json;
use studio_kit_rs::port;

const DOC_REQ: Model = Model {
    fields: &[("name", Field::Str(None)), ("content", Field::Str(None))],
};

const EXPORT_DIR_REQ: Model = Model {
    fields: &[("export_dir", Field::Str(None))],
};

fn kit_err(e: String) -> Response {
    if e.starts_with("FileNotFoundError:") {
        web::detail(404, web::exc_message(&e))
    } else {
        web::detail(400, web::exc_message(&e))
    }
}

pub async fn handle(route: &str, params: HashMap<String, String>, req: Request) -> Response {
    match route {
        "GET /api/kit/overview" => {
            let Ok(settings) = port::load_kit_settings() else {
                return web::internal_error();
            };
            let Ok(templates) = port::list_templates() else {
                return web::internal_error();
            };
            let Ok(docs) = port::list_docs() else {
                return web::internal_error();
            };
            let Ok(genres) = port::list_genres() else {
                return web::internal_error();
            };
            let Ok(personas) = port::list_personas() else {
                return web::internal_error();
            };
            let Ok(workflows) = port::list_workflows() else {
                return web::internal_error();
            };
            let Ok(dd) = port::design_dir() else {
                return web::internal_error();
            };
            web::json(&json!({
                "settings": settings,
                "templates": templates,
                "docs": docs,
                "genres": genres,
                "personas": personas,
                "workflows": workflows,
                "design_dir": dd.to_string_lossy(),
            }))
        }
        "POST /api/kit/settings" => {
            let body = match web::read_body(req).await {
                Ok(b) => b,
                Err(resp) => return resp,
            };
            let (genre, persona, rg) = match body {
                BodyIn::Json(ref v @ PyVal::Dict(_)) => (
                    v.get("genre").and_then(|x| match x {
                        PyVal::Str(s) => s.to_string_opt(),
                        _ => None,
                    }),
                    v.get("persona").and_then(|x| match x {
                        PyVal::Str(s) => s.to_string_opt(),
                        _ => None,
                    }),
                    v.get("review_gate").and_then(|x| match x {
                        PyVal::Bool(b) => Some(*b),
                        _ => None,
                    }),
                ),
                _ => (None, None, None),
            };
            match port::save_kit_settings(genre, persona, rg) {
                Ok(v) => web::json(&v),
                Err(e) => kit_err(e),
            }
        }
        "GET /api/kit/doc/{name}" => {
            let name = params.get("name").cloned().unwrap_or_default();
            match port::read_doc(name) {
                Ok(v) => web::json(&v),
                Err(e) => kit_err(e),
            }
        }
        "POST /api/kit/doc" => {
            let body = match web::read_body(req).await {
                Ok(b) => b,
                Err(resp) => return resp,
            };
            match DOC_REQ.validate(&body) {
                Ok(f) => match port::write_doc(f.str("name"), f.str("content")) {
                    Ok(v) => web::json(&v),
                    Err(e) => kit_err(e),
                },
                Err(resp) => resp,
            }
        }
        "GET /api/kit/genre/{name}" => {
            let name = params.get("name").cloned().unwrap_or_default();
            match port::genre_sheet(name.clone()) {
                Ok(text) if !text.is_empty() => web::json(&json!({"name": name, "content": text})),
                Ok(_) => web::detail(404, &format!("No genre sheet named {name}")),
                Err(e) => kit_err(e),
            }
        }
        "GET /api/kit/persona/{name}" => {
            let name = params.get("name").cloned().unwrap_or_default();
            match port::persona_text(name.clone()) {
                Ok(text) if !text.is_empty() => web::json(&json!({"name": name, "content": text})),
                Ok(_) => web::detail(404, &format!("No persona named {name}")),
                Err(e) => kit_err(e),
            }
        }
        "GET /api/kit/workflow/{name}" => {
            let name = params.get("name").cloned().unwrap_or_default();
            match port::workflow_text(name.clone()) {
                Ok(text) => web::json(&json!({"name": name, "content": text})),
                Err(e) => kit_err(e),
            }
        }
        "GET /api/kit/provenance" => match port::load_provenance() {
            Ok(v) => web::json(&v),
            Err(_) => web::internal_error(),
        },
        "POST /api/kit/provenance" => {
            let body = match web::read_body(req).await {
                Ok(b) => b,
                Err(resp) => return resp,
            };
            let BodyIn::Json(ref v @ PyVal::Dict(_)) = body else {
                return web::detail(422, "Input should be a valid dictionary");
            };
            let s = |k: &str| {
                v.get(k)
                    .and_then(|x| match x {
                        PyVal::Str(st) => st.to_string_opt(),
                        _ => None,
                    })
                    .unwrap_or_default()
            };
            let files = match v.get("files") {
                Some(PyVal::List(items)) => Some(
                    items
                        .iter()
                        .filter_map(|x| match x {
                            PyVal::Str(st) => st.to_string_opt(),
                            _ => None,
                        })
                        .collect(),
                ),
                _ => None,
            };
            match port::record_provenance(
                s("key"),
                s("source"),
                s("license"),
                s("author"),
                s("origin"),
                String::new(),
                String::new(),
                files,
                s("notes"),
            ) {
                Ok(res) => web::json(&res),
                Err(e) => kit_err(e),
            }
        }
        "POST /api/kit/validate-assets" => match port::validate_assets(None) {
            Ok(v) => web::json(&v),
            Err(e) => kit_err(e),
        },
        "GET /api/kit/release-checklist/{target}" => {
            let target = params.get("target").cloned().unwrap_or_default();
            match port::release_checklist(target) {
                Ok(v) => web::json(&v),
                Err(e) => kit_err(e),
            }
        }
        "POST /api/kit/itch-zip" => {
            let body = match web::read_body(req).await {
                Ok(b) => b,
                Err(resp) => return resp,
            };
            match EXPORT_DIR_REQ.validate(&body) {
                Ok(f) => match port::make_itch_zip(f.str("export_dir")) {
                    Ok(v) => web::json(&v),
                    Err(e) => kit_err(e),
                },
                Err(resp) => resp,
            }
        }
        "POST /api/kit/lua-rules" => {
            let body = match web::read_body(req).await {
                Ok(b) => b,
                Err(resp) => return resp,
            };
            match DOC_REQ.validate(&body) {
                Ok(f) => match port::lua_rule_warnings(f.str("content")) {
                    Ok(warnings) => web::json(&json!({"warnings": warnings})),
                    Err(e) => kit_err(e),
                },
                Err(resp) => resp,
            }
        }
        _ => web::internal_error(),
    }
}
