//! Glue from the front door to `recipe-dsl-rs`: `POST /api/recipe/validate`.

use std::collections::HashMap;

use axum::body::to_bytes;
use axum::extract::Request;
use axum::response::Response;
use codeforge_web as web;
use recipe_dsl_rs::port;
use serde_json::{Value, json};

pub async fn handle(route: &str, _params: HashMap<String, String>, req: Request) -> Response {
    if route == "POST /api/recipe/validate" {
        let Ok(bytes) = to_bytes(req.into_body(), 8 * 1024 * 1024).await else {
            return web::detail(400, "Could not read body");
        };
        let val: Value = match serde_json::from_slice(&bytes) {
            Ok(v) => v,
            Err(e) => return web::detail(400, &e.to_string()),
        };
        return match port::validate_recipe(val) {
            Ok((ok, errs)) => web::json(&json!({ "valid": ok, "errors": errs })),
            Err(_) => web::internal_error(),
        };
    }
    web::internal_error()
}
