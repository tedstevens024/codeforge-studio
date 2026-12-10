//! What FastAPI 0.128 / Starlette / pydantic 2.12 do around CodeForge's route functions, so a Rust
//! route answers exactly what the Python route answered:
//!
//! - [`read_body`]: FastAPI's body reading (content types it parses as JSON, `json_invalid`
//!   errors with Python's messages and positions, 400 "There was an error parsing the body");
//! - [`Model`]: a pydantic request model with `str`/`bool`/... fields and pydantic's lax rules and
//!   error objects (`missing`, `string_type`, `bool_parsing`, `model_attributes_type`, ...);
//! - responses: [`json`] (Starlette `JSONResponse`), [`detail`] (`HTTPException`),
//!   [`internal_error`] (Starlette's 500).

pub mod level_audit;
pub mod mt19937;
pub mod nd;
pub mod np_random;
mod np_ziggurat;
pub mod pil;
pub mod pyjson;
pub mod pyval;

use axum::body::Body;
use axum::extract::Request;
use axum::http::{HeaderValue, StatusCode, header};
use axum::response::{IntoResponse, Response};
use pyjson::{PyStr, PyVal};
use serde_json::Value;

// ---------------------------------------------------------------------------------------------
// Responses
// ---------------------------------------------------------------------------------------------

fn json_bytes(status: StatusCode, body: String) -> Response {
    let mut r = Response::new(Body::from(body));
    *r.status_mut() = status;
    r.headers_mut().insert(
        header::CONTENT_TYPE,
        HeaderValue::from_static("application/json"),
    );
    r
}

/// Starlette `JSONResponse(value)` with status 200.
pub fn json(v: &Value) -> Response {
    json_bytes(StatusCode::OK, pyjson::dumps_compact(v))
}

/// `JSONResponse` with a status.
pub fn json_status(status: u16, v: &Value) -> Response {
    json_bytes(
        StatusCode::from_u16(status).unwrap_or(StatusCode::OK),
        pyjson::dumps_compact(v),
    )
}

/// `raise HTTPException(status_code, detail=msg)`.
pub fn detail(status: u16, msg: &str) -> Response {
    json_status(status, &serde_json::json!({ "detail": msg }))
}

/// An uncaught exception: Starlette's `ServerErrorMiddleware` answer.
pub fn internal_error() -> Response {
    let mut r = (StatusCode::INTERNAL_SERVER_ERROR, "Internal Server Error").into_response();
    r.headers_mut().insert(
        header::CONTENT_TYPE,
        HeaderValue::from_static("text/plain; charset=utf-8"),
    );
    r
}

/// The message of a port error `"ExceptionType: message"`, as `str(exc)` gives it.
pub fn exc_message(e: &str) -> &str {
    match e.split_once(": ") {
        Some((kind, msg))
            if kind.chars().all(|c| c.is_ascii_alphanumeric() || c == '_')
                && kind.ends_with("Error") =>
        {
            msg
        }
        Some((kind, msg))
            if kind == "Exception" || kind.ends_with("Exception") || kind == "StopIteration" =>
        {
            msg
        }
        _ => e,
    }
}

/// FastAPI's request-validation answer: 422 `{"detail": [errors]}`; Starlette's 500 when an error
/// echoes an input JSON cannot hold (NaN, a lone surrogate).
pub fn validation_error(errors: &[PyVal]) -> Response {
    let body = PyVal::Dict(vec![(PyStr::new("detail"), PyVal::List(errors.to_vec()))]);
    match pyjson::dumps_py(&body) {
        Ok(text) => json_bytes(StatusCode::UNPROCESSABLE_ENTITY, text),
        Err(_) => internal_error(),
    }
}

// ---------------------------------------------------------------------------------------------
// Body reading (fastapi/routing.py `get_request_handler.app`)
// ---------------------------------------------------------------------------------------------

/// The body FastAPI hands to validation.
#[derive(Debug, Clone, PartialEq)]
pub enum BodyIn {
    /// No body bytes: validation sees `None`.
    Empty,
    /// Parsed JSON.
    Json(PyVal),
    /// A content type FastAPI does not parse: validation sees the raw bytes.
    Raw(Vec<u8>),
}

fn is_json_content_type(ct: &str) -> bool {
    // email.message.Message: the type is the part before ';', lower-cased; a value without '/'
    // counts as text/plain.
    let main = ct
        .split(';')
        .next()
        .unwrap_or("")
        .trim()
        .to_ascii_lowercase();
    let Some((maintype, subtype)) = main.split_once('/') else {
        return false;
    };
    maintype == "application" && (subtype == "json" || subtype.ends_with("+json"))
}

/// Reads the body as FastAPI does; `Err` is the response FastAPI gives instead of calling the route.
pub async fn read_body(req: Request) -> Result<BodyIn, Response> {
    let ct = req
        .headers()
        .get(header::CONTENT_TYPE)
        .map(|v| String::from_utf8_lossy(v.as_bytes()).to_string());
    let bytes = axum::body::to_bytes(req.into_body(), usize::MAX)
        .await
        .map_err(|_| detail(400, "There was an error parsing the body"))?;
    if bytes.is_empty() {
        return Ok(BodyIn::Empty);
    }
    let parse = match &ct {
        None => true,
        Some(c) if c.is_empty() => true,
        Some(c) => is_json_content_type(c),
    };
    if !parse {
        return Ok(BodyIn::Raw(bytes.to_vec()));
    }
    match pyjson::loads_bytes(&bytes) {
        Ok(v) => Ok(BodyIn::Json(v)),
        Err(pyjson::LoadError::Json(e)) => {
            let err = PyVal::Dict(vec![
                (PyStr::new("type"), PyVal::Str(PyStr::new("json_invalid"))),
                (
                    PyStr::new("loc"),
                    PyVal::List(vec![
                        PyVal::Str(PyStr::new("body")),
                        PyVal::Int(e.pos.to_string()),
                    ]),
                ),
                (
                    PyStr::new("msg"),
                    PyVal::Str(PyStr::new("JSON decode error")),
                ),
                (PyStr::new("input"), PyVal::Dict(vec![])),
                (
                    PyStr::new("ctx"),
                    PyVal::Dict(vec![(PyStr::new("error"), PyVal::Str(PyStr::new(e.msg)))]),
                ),
            ]);
            Err(validation_error(&[err]))
        }
        Err(pyjson::LoadError::Other) => Err(detail(400, "There was an error parsing the body")),
    }
}

// ---------------------------------------------------------------------------------------------
// pydantic request models
// ---------------------------------------------------------------------------------------------

/// A field type of a request model, with its default when the field is optional.
#[derive(Clone, Debug)]
pub enum Field {
    Str(Option<&'static str>),
    Bool(Option<bool>),
    OptDict,
}

/// The validated fields, by name.
#[derive(Clone, Debug, Default)]
pub struct Fields {
    values: Vec<(&'static str, Value)>,
}

impl Fields {
    pub fn str(&self, name: &str) -> String {
        self.get(name)
            .and_then(Value::as_str)
            .unwrap_or_default()
            .to_string()
    }
    pub fn bool(&self, name: &str) -> bool {
        self.get(name).and_then(Value::as_bool).unwrap_or(false)
    }
    pub fn opt_value(&self, name: &str) -> Option<Value> {
        self.get(name)
            .and_then(|v| if v.is_null() { None } else { Some(v.clone()) })
    }
    pub fn get(&self, name: &str) -> Option<&Value> {
        self.values.iter().find(|(n, _)| *n == name).map(|(_, v)| v)
    }
}

fn s(text: &str) -> PyVal {
    PyVal::Str(PyStr::new(text))
}

fn error(kind: &str, loc: &[PyVal], msg: &str, input: PyVal) -> PyVal {
    let mut l = vec![s("body")];
    l.extend_from_slice(loc);
    PyVal::Dict(vec![
        (PyStr::new("type"), s(kind)),
        (PyStr::new("loc"), PyVal::List(l)),
        (PyStr::new("msg"), s(msg)),
        (PyStr::new("input"), input),
    ])
}

/// pydantic `bool` in lax mode.
fn lax_bool(v: &PyVal) -> Result<bool, (&'static str, &'static str)> {
    const PARSE: (&str, &str) = (
        "bool_parsing",
        "Input should be a valid boolean, unable to interpret input",
    );
    const TYPE: (&str, &str) = ("bool_type", "Input should be a valid boolean");
    match v {
        PyVal::Bool(b) => Ok(*b),
        PyVal::Int(d) => match d.as_str() {
            "0" => Ok(false),
            "1" => Ok(true),
            _ => Err(PARSE),
        },
        PyVal::Float(f) => {
            if *f == 0.0 {
                Ok(false)
            } else if *f == 1.0 {
                Ok(true)
            } else {
                Err(TYPE)
            }
        }
        PyVal::Str(st) => {
            let text = st.to_string_opt().unwrap_or_default().to_lowercase();
            match text.as_str() {
                "0" | "off" | "f" | "false" | "n" | "no" => Ok(false),
                "1" | "on" | "t" | "true" | "y" | "yes" => Ok(true),
                _ => Err(PARSE),
            }
        }
        _ => Err(TYPE),
    }
}

/// A pydantic `BaseModel` used as a FastAPI body parameter.
pub struct Model {
    pub fields: &'static [(&'static str, Field)],
}

impl Model {
    /// Validates the body; `Err` is FastAPI's 422 (or 500) response.
    pub fn validate(&self, body: &BodyIn) -> Result<Fields, Response> {
        let input = match body {
            BodyIn::Empty | BodyIn::Json(PyVal::None) => {
                let required = self
                    .fields
                    .iter()
                    .any(|(_, f)| matches!(f, Field::Str(None) | Field::Bool(None)));
                if required {
                    return Err(validation_error(&[PyVal::Dict(vec![
                        (PyStr::new("type"), s("missing")),
                        (PyStr::new("loc"), PyVal::List(vec![s("body")])),
                        (PyStr::new("msg"), s("Field required")),
                        (PyStr::new("input"), PyVal::None),
                    ])]));
                }
                PyVal::Dict(vec![])
            }
            BodyIn::Json(v @ PyVal::Dict(_)) => v.clone(),
            BodyIn::Json(other) => return Err(validation_error(&[not_a_dict(other.clone())])),
            BodyIn::Raw(bytes) => {
                // jsonable_encoder turns the bytes into text for the error's input.
                let text = String::from_utf8_lossy(bytes).to_string();
                return Err(validation_error(&[not_a_dict(s(&text))]));
            }
        };
        let mut errors = Vec::new();
        let mut out = Fields::default();
        for (name, field) in self.fields {
            let loc = [s(name)];
            match (input.get(name), field) {
                (None, Field::Str(Some(d))) => out.values.push((name, Value::String((*d).into()))),
                (None, Field::Bool(Some(d))) => out.values.push((name, Value::Bool(*d))),
                (None, Field::OptDict) | (Some(PyVal::None), Field::OptDict) => {
                    out.values.push((name, Value::Null));
                }
                (Some(v @ PyVal::Dict(_)), Field::OptDict) => match pyjson::dumps_py(v) {
                    Ok(txt) => match serde_json::from_str::<Value>(&txt) {
                        Ok(jv) => out.values.push((name, jv)),
                        Err(_) => return Err(internal_error()),
                    },
                    Err(_) => return Err(internal_error()),
                },
                (Some(v), Field::OptDict) => {
                    errors.push(error(
                        "dict_type",
                        &loc,
                        "Input should be a valid dictionary",
                        v.clone(),
                    ));
                }
                (None, _) => errors.push(error("missing", &loc, "Field required", input.clone())),
                (Some(PyVal::Str(st)), Field::Str(_)) => match st.to_string_opt() {
                    Some(text) => out.values.push((name, Value::String(text))),
                    // pydantic keeps the lone surrogate; the response that follows cannot be
                    // encoded, so the request ends in Starlette's 500.
                    None => return Err(internal_error()),
                },
                (Some(v), Field::Str(_)) => {
                    errors.push(error(
                        "string_type",
                        &loc,
                        "Input should be a valid string",
                        v.clone(),
                    ));
                }
                (Some(v), Field::Bool(_)) => match lax_bool(v) {
                    Ok(b) => out.values.push((name, Value::Bool(b))),
                    Err((kind, msg)) => errors.push(error(kind, &loc, msg, v.clone())),
                },
            }
        }
        if !errors.is_empty() {
            return Err(validation_error(&errors));
        }
        Ok(out)
    }
}

fn not_a_dict(input: PyVal) -> PyVal {
    PyVal::Dict(vec![
        (PyStr::new("type"), s("model_attributes_type")),
        (PyStr::new("loc"), PyVal::List(vec![s("body")])),
        (
            PyStr::new("msg"),
            s("Input should be a valid dictionary or object to extract fields from"),
        ),
        (PyStr::new("input"), input),
    ])
}

/// FastAPI's optional token check (`CODEFORGE_AUTH_TOKEN`), applied to every `/api/` request:
/// `Some(401 response)` when the token is required and missing or wrong.
pub fn auth_rejects(
    path: &str,
    header_token: Option<&str>,
    query: Option<&str>,
) -> Option<Response> {
    if !path.starts_with("/api/") {
        return None;
    }
    let expected = std::env::var("CODEFORGE_AUTH_TOKEN").unwrap_or_default();
    let expected = expected.trim();
    if expected.is_empty() {
        return None;
    }
    let from_query = query.and_then(|q| {
        q.split('&').find_map(|kv| {
            let (k, v) = kv.split_once('=').unwrap_or((kv, ""));
            (k == "token").then(|| percent_decode(v))
        })
    });
    let tok = header_token.map(str::to_string).or(from_query);
    let ok = tok.is_some_and(|t| t.trim() == expected);
    (!ok).then(|| detail(401, "Unauthorized: invalid X-CodeForge-Token"))
}

/// `application/x-www-form-urlencoded` value decoding, as Starlette's query parser does.
pub fn percent_decode(v: &str) -> String {
    let b = v.as_bytes();
    let mut out = Vec::with_capacity(b.len());
    let mut i = 0;
    while i < b.len() {
        match b[i] {
            b'+' => out.push(b' '),
            b'%' if i + 2 < b.len() => {
                let h = std::str::from_utf8(&b[i + 1..i + 3])
                    .ok()
                    .and_then(|h| u8::from_str_radix(h, 16).ok());
                match h {
                    Some(x) => {
                        out.push(x);
                        i += 2;
                    }
                    None => out.push(b'%'),
                }
            }
            c => out.push(c),
        }
        i += 1;
    }
    String::from_utf8_lossy(&out).to_string()
}

#[cfg(test)]
mod tests;
