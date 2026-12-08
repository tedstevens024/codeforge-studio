//! Glue from the front door to `asset-library-rs`:
//! `GET /api/library/search`, `POST /api/library/rebuild`, `GET /api/library/duplicates`,
//! `GET /api/library/superseded`, `POST /api/library/archive`.

use std::collections::HashMap;
use std::path::PathBuf;

use asset_library_rs::port;
use axum::extract::Request;
use axum::response::Response;
use codeforge_web::{self as web, BodyIn, pyjson::PyVal};
use serde_json::{Value, json};

fn active_output_dir() -> Option<PathBuf> {
    workspaces_rs::port::workspace_path(None, "output").ok()
}

fn parse_query(q: Option<&str>) -> HashMap<String, String> {
    let mut out = HashMap::new();
    let Some(qs) = q else { return out };
    for pair in qs.split('&') {
        if pair.is_empty() {
            continue;
        }
        let (k, v) = pair.split_once('=').unwrap_or((pair, ""));
        out.insert(pct_decode(k), pct_decode(v));
    }
    out
}

fn pct_decode(s: &str) -> String {
    let b = s.as_bytes();
    let mut out = Vec::with_capacity(b.len());
    let mut i = 0;
    while i < b.len() {
        if b[i] == b'+' {
            out.push(b' ');
            i += 1;
        } else if b[i] == b'%' && i + 2 < b.len() {
            if let Ok(hex) = std::str::from_utf8(&b[i + 1..i + 3])
                && let Ok(val) = u8::from_str_radix(hex, 16)
            {
                out.push(val);
                i += 3;
                continue;
            }
            out.push(b[i]);
            i += 1;
        } else {
            out.push(b[i]);
            i += 1;
        }
    }
    String::from_utf8_lossy(&out).into_owned()
}

pub async fn handle(route: &str, _params: HashMap<String, String>, req: Request) -> Response {
    let out_dir = active_output_dir();
    match route {
        "GET /api/library/search" => {
            let qp = parse_query(req.uri().query());
            let q = qp.get("q").cloned().unwrap_or_default();
            let category = qp.get("category").cloned();
            let project_id = qp.get("project_id").cloned();
            let fav = qp
                .get("favorite")
                .map(|s| matches!(s.to_lowercase().as_str(), "1" | "true" | "yes" | "on"))
                .unwrap_or(false);
            match port::search_library(q, category, project_id, fav, 200, out_dir) {
                Ok(assets) => web::json(&json!({ "assets": assets })),
                Err(_) => web::internal_error(),
            }
        }
        "POST /api/library/rebuild" => match port::rebuild_library_index(out_dir) {
            Ok(v) => web::json(&v),
            Err(_) => web::internal_error(),
        },
        "GET /api/library/duplicates" => match port::find_duplicate_groups(out_dir) {
            Ok(dups) => web::json(&json!({ "duplicates": dups })),
            Err(_) => web::internal_error(),
        },
        "GET /api/library/superseded" => match port::find_superseded_builds(out_dir) {
            Ok(v) => web::json(&v),
            Err(_) => web::internal_error(),
        },
        "POST /api/library/archive" => {
            let body = match web::read_body(req).await {
                Ok(b) => b,
                Err(resp) => return resp,
            };
            let asset_ids: Vec<String> = match body {
                BodyIn::Empty | BodyIn::Json(PyVal::None) => Vec::new(),
                BodyIn::Json(ref v @ PyVal::Dict(_)) => match v.get("asset_ids") {
                    None | Some(PyVal::None) => Vec::new(),
                    Some(PyVal::List(items)) => items
                        .iter()
                        .filter_map(|x| match x {
                            PyVal::Str(st) => st.to_string_opt(),
                            _ => None,
                        })
                        .collect(),
                    _ => return web::detail(422, "Input should be a valid list"),
                },
                _ => return web::detail(422, "Input should be a valid dictionary"),
            };
            if asset_ids.is_empty() {
                return web::json(&json!({
                    "archived": [],
                    "skipped": [],
                    "archived_count": 0,
                    "freed_bytes": 0,
                    "freed_mb": 0.0,
                }));
            }
            match port::archive_assets(asset_ids, out_dir) {
                Ok(v) => web::json(&v),
                Err(_) => web::internal_error(),
            }
        }
        _ => web::internal_error(),
    }
}
