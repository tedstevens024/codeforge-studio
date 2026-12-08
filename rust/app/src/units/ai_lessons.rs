//! Glue from the front door to `ai-lessons-rs`: `POST /api/ai/distill`.

use std::collections::HashMap;

use ai_lessons_rs::port;
use axum::extract::Request;
use axum::response::Response;
use codeforge_web as web;
use serde_json::json;

fn query_i64(q: Option<&str>, key: &str, def: i64) -> i64 {
    let Some(qs) = q else { return def };
    for pair in qs.split('&') {
        if let Some((k, v)) = pair.split_once('=')
            && k == key
            && let Ok(n) = v.parse::<i64>()
        {
            return n;
        }
    }
    def
}

pub async fn handle(route: &str, _params: HashMap<String, String>, req: Request) -> Response {
    if route == "POST /api/ai/distill" {
        let mc = query_i64(req.uri().query(), "min_count", 2);
        return match port::write_lessons(mc) {
            Ok(lessons) => web::json(&json!({ "lessons": lessons })),
            Err(_) => web::internal_error(),
        };
    }
    web::internal_error()
}
