//! Glue from the front door to `projects-rs`: `GET /api/projects` and `POST /api/projects`
//! (`api_get_projects`, `api_save_project`).

use std::collections::HashMap;

use axum::extract::Request;
use axum::response::Response;
use codeforge_web::{self as web, Field, Model};
use projects_rs::port;
use serde_json::json;

const SAVE: Model = Model {
    fields: &[
        ("project_id", Field::Str(None)),
        ("name", Field::Str(None)),
        ("style_bible", Field::OptDict),
    ],
};

pub async fn handle(route: &str, _params: HashMap<String, String>, req: Request) -> Response {
    if route == "GET /api/projects" {
        return match port::load_projects() {
            Ok(mut data) => {
                if let Some(obj) = data.as_object_mut() {
                    obj.insert(
                        "batch_presets".into(),
                        json!([
                            "WWII Bunker Pack",
                            "Sci-Fi Corridor Pack",
                            "Dungeon RPG Pack"
                        ]),
                    );
                }
                web::json(&data)
            }
            Err(_) => web::internal_error(),
        };
    }
    let body = match web::read_body(req).await {
        Ok(b) => b,
        Err(resp) => return resp,
    };
    if route == "POST /api/projects" {
        return match SAVE.validate(&body) {
            Ok(f) => match port::create_or_update_project(
                f.str("project_id"),
                f.str("name"),
                f.opt_value("style_bible"),
            ) {
                Ok(v) => web::json(&v),
                Err(_) => web::internal_error(),
            },
            Err(resp) => resp,
        };
    }
    web::internal_error()
}
