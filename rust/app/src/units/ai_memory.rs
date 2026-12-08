//! Glue from the front door to `ai-memory-rs`:
//! `GET /api/ai/memory`, `GET /api/ai/failures`.

use std::collections::HashMap;

use ai_memory_rs::port;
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
    match route {
        "GET /api/ai/memory" => {
            let lim = query_i64(req.uri().query(), "limit", 30);
            match port::list_ai_wins(lim) {
                Ok(wins) => web::json(&json!({ "wins": wins })),
                Err(_) => web::internal_error(),
            }
        }
        "GET /api/ai/failures" => {
            let lim = query_i64(req.uri().query(), "limit", 100);
            match port::list_ai_failures(lim) {
                Ok(fails) => web::json(&json!({ "failures": fails })),
                Err(_) => web::internal_error(),
            }
        }
        _ => web::internal_error(),
    }
}
