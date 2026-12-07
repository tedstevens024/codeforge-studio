//! Glue from the front door to `workspaces-rs`: the five `/api/workspaces` routes of server.py
//! (`api_list_workspaces`, `api_create_workspace`, `api_rename_workspace`,
//! `api_select_workspace`, `api_remove_workspace`).

use std::collections::HashMap;

use axum::extract::Request;
use axum::response::Response;
use codeforge_web::{self as web, Field, Model};
use serde_json::{Value, json};
use workspaces_rs::port;

const CREATE: Model = Model {
    fields: &[
        ("name", Field::Str(None)),
        ("description", Field::Str(Some(""))),
    ],
};
const RENAME: Model = Model {
    fields: &[
        ("workspace_id", Field::Str(None)),
        ("new_name", Field::Str(None)),
    ],
};
const SELECT: Model = Model {
    fields: &[("workspace_id", Field::Str(None))],
};
const REMOVE: Model = Model {
    fields: &[
        ("workspace_id", Field::Str(None)),
        ("delete_files", Field::Bool(Some(false))),
    ],
};

/// server.py `_apply_active_workspace_to_server`: the server switches its output folder to the
/// active workspace and answers the detailed list. While routes are still answered by the Python
/// server, it is told to switch as well.
async fn apply_active_workspace() -> Result<Value, String> {
    // get_workspace_paths() for the active workspace creates its folders first.
    port::get_workspace_paths(None)?;
    let state = port::list_detailed_plain()?;
    if let Some(active) = state.get("active_workspace").and_then(Value::as_str) {
        crate::original::notify_original(
            "/api/workspaces/select",
            json!({ "workspace_id": active }).to_string(),
        )
        .await;
    }
    Ok(state)
}

/// A route body: `try: res = f(...); res["state"] = apply(); return res` and
/// `except Exception as exc: raise HTTPException(400, str(exc))`.
async fn with_state(result: Result<Value, String>) -> Response {
    let mut res = match result {
        Ok(v) => v,
        Err(e) => return web::detail(400, web::exc_message(&e)),
    };
    match apply_active_workspace().await {
        Ok(state) => {
            res["state"] = state;
            web::json(&res)
        }
        Err(e) => web::detail(400, web::exc_message(&e)),
    }
}

/// `route` is the route as wired (`GET /users/{id}`, or `*`), `params` its path parameters.
pub async fn handle(route: &str, _params: HashMap<String, String>, req: Request) -> Response {
    if route == "GET /api/workspaces" {
        return match port::list_detailed_plain() {
            Ok(v) => web::json(&v),
            Err(_) => web::internal_error(),
        };
    }
    let body = match web::read_body(req).await {
        Ok(b) => b,
        Err(resp) => return resp,
    };
    match route {
        "POST /api/workspaces/create" => match CREATE.validate(&body) {
            Ok(f) => with_state(port::create_workspace(f.str("name"), f.str("description"))).await,
            Err(resp) => resp,
        },
        "POST /api/workspaces/rename" => match RENAME.validate(&body) {
            Ok(f) => {
                with_state(port::rename_workspace(
                    f.str("workspace_id"),
                    f.str("new_name"),
                ))
                .await
            }
            Err(resp) => resp,
        },
        "POST /api/workspaces/select" => match SELECT.validate(&body) {
            Ok(f) => with_state(port::select_workspace(f.str("workspace_id"))).await,
            Err(resp) => resp,
        },
        "POST /api/workspaces/remove" => match REMOVE.validate(&body) {
            Ok(f) => {
                with_state(port::remove_workspace(
                    f.str("workspace_id"),
                    f.bool("delete_files"),
                ))
                .await
            }
            Err(resp) => resp,
        },
        _ => web::internal_error(),
    }
}
