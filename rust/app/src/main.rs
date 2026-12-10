mod original;
mod units;
mod core_reads;
mod py_routes;
mod web_static;

/// server.py `_optional_auth_middleware`: the token check on `/api/` and `no-store` on the pages.
async fn auth(
    req: axum::extract::Request,
    next: axum::middleware::Next,
) -> axum::response::Response {
    let path = req.uri().path().to_string();
    let header_tok = req
        .headers()
        .get("x-codeforge-token")
        .and_then(|v| v.to_str().ok())
        .map(str::to_string);
    if let Some(denied) =
        codeforge_web::auth_rejects(&path, header_tok.as_deref(), req.uri().query())
    {
        return denied;
    }
    // FastAPI answers 404 itself for any path server.py does not serve (after the auth check above).
    if core_reads::unknown_to_python(&path) {
        return codeforge_web::detail(404, "Not Found");
    }
    let mut resp = next.run(req).await;
    if matches!(path.as_str(), "/" | "/levels" | "/engine-editor") || path.starts_with("/static/") {
        resp.headers_mut().insert(
            axum::http::header::CACHE_CONTROL,
            axum::http::HeaderValue::from_static("no-store, must-revalidate"),
        );
    }
    resp
}

use std::net::SocketAddr;

use axum::serve::ListenerExt;
use original::shutdown_signal;

#[tokio::main]
async fn main() {
    original::report_fallbacks();
    let original = original::Original::start().await;
    let app = web_static::routes()
        .merge(core_reads::routes())
        .merge(units::router())
        .with_state(original.clone())
        .layer(axum::middleware::from_fn(auth));
    // server.py: `--port` (PORT here, as rust-anything starts it) or CODEFORGE_PORT, default 8787;
    // `--host` or CODEFORGE_HOST, default 127.0.0.1.
    let port: u16 = std::env::var("PORT")
        .ok()
        .or_else(|| std::env::var("CODEFORGE_PORT").ok())
        .and_then(|p| p.parse().ok())
        .unwrap_or(8787);
    let host: std::net::IpAddr = std::env::var("CODEFORGE_HOST")
        .ok()
        .and_then(|h| h.parse().ok())
        .unwrap_or(std::net::IpAddr::from([127, 0, 0, 1]));
    let listener = tokio::net::TcpListener::bind(SocketAddr::from((host, port)))
        .await
        .expect("binding the port");
    let listener = listener.tap_io(|tcp| {
        let _ = tcp.set_nodelay(true);
    });
    let serving = axum::serve(listener, app).with_graceful_shutdown(shutdown_signal());
    tokio::select! {
        served = std::future::IntoFuture::into_future(serving) => served.expect("serving"),
        () = async {
            shutdown_signal().await;
            tokio::time::sleep(std::time::Duration::from_secs(10)).await;
        } => {}
    }
    original.stop();
}
