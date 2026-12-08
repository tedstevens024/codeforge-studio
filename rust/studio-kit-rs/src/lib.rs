//! Python bindings for `generators/studio_kit.py`: generated from the signatures in `port.rs` by rust-anything.
//! Regenerate with `rust-anything refresh` after changing them.

#![allow(clippy::too_many_arguments)]
// Without the module (a front door links the crate as a plain library) nothing calls these.
#![cfg_attr(not(feature = "python-module"), allow(dead_code, unused_imports))]

use pyo3::prelude::*;

pub mod js;
pub mod port;
pub mod pyconv;
pub mod pynum;

#[allow(unused_imports)]
use pynum::Num;

fn error(message: String) -> PyErr {
    use pyo3::exceptions as e;
    const ORIGINAL_PACKAGES: &[&str] = &["generators"];
    /// The subclass that prints the message, made once per original class and kept, so every raise
    /// of the class gives the same type. It pickles through `_unpickled_error`, since pickle looks the
    /// name up and finds the original.
    fn printing<'py>(
        py: Python<'py>,
        class: &Bound<'py, pyo3::types::PyType>,
        base_str: &Bound<'py, PyAny>,
    ) -> Option<Bound<'py, pyo3::types::PyType>> {
        static MADE: pyo3::sync::PyOnceLock<Py<pyo3::types::PyDict>> =
            pyo3::sync::PyOnceLock::new();
        let made = MADE
            .get_or_init(py, || pyo3::types::PyDict::new(py).unbind())
            .bind(py);
        if let Ok(Some(found)) = made.get_item(class) {
            return found.cast_into().ok();
        }
        let attrs = pyo3::types::PyDict::new(py);
        attrs.set_item("__str__", base_str).ok()?;
        for key in ["__module__", "__qualname__", "__doc__"] {
            attrs.set_item(key, class.getattr(key).ok()?).ok()?;
        }
        static REDUCE: pyo3::sync::PyOnceLock<Option<Py<PyAny>>> = pyo3::sync::PyOnceLock::new();
        let reduce = REDUCE.get_or_init(py, || {
            let rebuild = NATIVE.get(py)?.bind(py).getattr("_unpickled_error").ok()?;
            let globals = pyo3::types::PyDict::new(py);
            py.run(
                cr"
def make(rebuild):
    def __reduce__(self):
        kind = f'{type(self).__module__}.{type(self).__name__}'
        state = getattr(self, '__dict__', None)
        return (rebuild, (kind, str(self)), state) if state else (rebuild, (kind, str(self)))
    return __reduce__
",
                Some(&globals),
                None,
            )
            .ok()?;
            Some(
                globals
                    .get_item("make")
                    .ok()??
                    .call1((rebuild,))
                    .ok()?
                    .unbind(),
            )
        });
        if let Some(reduce) = reduce {
            attrs.set_item("__reduce__", reduce.bind(py)).ok()?;
        }
        let built = py
            .import("builtins")
            .ok()?
            .getattr("type")
            .ok()?
            .call1((class.name().ok()?, (class,), attrs))
            .ok()?;
        let kept = made
            .call_method1("setdefault", (class, &built))
            .unwrap_or(built);
        kept.cast_into().ok()
    }
    /// The class made without running its `__init__`, for a constructor that takes other arguments
    /// than the message (or none): `__new__` keeps the message as the exception's `args`. A class
    /// whose own `__str__` reads what its `__init__` would have set is raised through a subclass of
    /// the same name and module that prints the message, so `except` on the class still catches it.
    fn without_init<'py>(
        py: Python<'py>,
        class: &Bound<'py, pyo3::types::PyType>,
        text: &str,
    ) -> Option<Bound<'py, PyAny>> {
        let builtins = py.import("builtins").ok()?;
        let base_str = builtins
            .getattr("BaseException")
            .ok()?
            .getattr("__str__")
            .ok()?;
        let target = if class.getattr("__str__").ok()?.is(&base_str) {
            class.clone()
        } else {
            printing(py, class, &base_str)?
        };
        let value = target.call_method1("__new__", (&target, text)).ok()?;
        // A `__new__` of the class's own may hand back another object: leave that one alone.
        if !value.is_instance(class).ok()? {
            return None;
        }
        // It may also drop its arguments: the message goes in `args` either way, through
        // `BaseException.args` itself, since the class may override `__setattr__`.
        builtins
            .getattr("BaseException")
            .ok()?
            .getattr("args")
            .ok()?
            .call_method1("__set__", (&value, (text,)))
            .ok()?;
        Some(value)
    }
    /// `Err("Kind: text")` for a `Kind` the match below does not know: a built-in exception's name or
    /// `package.module.Class`, called with the text, or made without its `__init__` when that takes
    /// other arguments. None when it names no `Exception` subclass or no instance can be made.
    fn named_error(kind: &str, text: &str) -> Option<PyErr> {
        Python::attach(|py| {
            // Each dotted part must be a Python identifier, by Python's own rules (`str.isidentifier`).
            let identifier = |part: &str| {
                pyo3::types::PyString::new(py, part)
                    .call_method0("isidentifier")
                    .and_then(|ok| ok.extract::<bool>())
                    .unwrap_or(false)
            };
            if !kind.split('.').all(identifier) {
                return None;
            }
            let (module, name) = kind.rsplit_once('.').unwrap_or(("builtins", kind));
            let target_mod = if module == "builtins" {
                py.import("builtins").ok()?.into_any()
            } else {
                let sys_modules = py.import("sys").ok()?.getattr("modules").ok()?;
                let top = module.split('.').next().unwrap_or(module);
                match sys_modules.get_item(module) {
                    Ok(loaded) => loaded,
                    Err(_) if ORIGINAL_PACKAGES.contains(&top) => {
                        py.import(module).ok()?.into_any()
                    }
                    Err(_) => return None,
                }
            };
            let class = target_mod.getattr(name).ok()?;
            let class = class.cast_into::<pyo3::types::PyType>().ok()?;
            if !class
                .is_subclass_of::<pyo3::exceptions::PyException>()
                .ok()?
            {
                return None;
            }
            let value = match class.call1((text,)) {
                Ok(value) if value.is_instance(&class).ok()? => value,
                _ => without_init(py, &class, text)?,
            };
            Some(PyErr::from_value(value))
        })
    }
    let (kind, text) = message.split_once(": ").unwrap_or(("", message.as_str()));
    let text = text.to_string();
    match kind {
        "TypeError" => e::PyTypeError::new_err(text),
        "KeyError" => key_error(text),
        "IndexError" => e::PyIndexError::new_err(text),
        "OverflowError" => e::PyOverflowError::new_err(text),
        "ZeroDivisionError" => e::PyZeroDivisionError::new_err(text),
        "AttributeError" => e::PyAttributeError::new_err(text),
        "RuntimeError" => e::PyRuntimeError::new_err(text),
        "NotImplementedError" => e::PyNotImplementedError::new_err(text),
        "LookupError" => e::PyLookupError::new_err(text),
        "ArithmeticError" => e::PyArithmeticError::new_err(text),
        "UnicodeError" => e::PyUnicodeError::new_err(text),
        "ValueError" => e::PyValueError::new_err(text),
        _ => named_error(kind, &text).unwrap_or_else(|| e::PyValueError::new_err(message)),
    }
}

fn key_error(text: String) -> PyErr {
    if text.is_empty() {
        return pyo3::exceptions::PyKeyError::new_err(());
    }
    let key = Python::attach(|py| {
        let literal = py
            .import("ast")
            .ok()?
            .call_method1("literal_eval", (&text,))
            .ok()
            .filter(|key| {
                key.repr()
                    .and_then(|r| r.extract::<String>())
                    .is_ok_and(|r| r == text)
            });
        if let Some(key) = literal {
            return Some(key.unbind());
        }
        static PRINTED: pyo3::sync::PyOnceLock<Option<Py<PyAny>>> = pyo3::sync::PyOnceLock::new();
        let printed = PRINTED.get_or_init(py, || {
            let globals = pyo3::types::PyDict::new(py);
            py.run(
                cr"
class KeyText(str):
    __slots__ = ()
    def __repr__(self):
        return str.__str__(self)
    def __reduce__(self):
        return (str, (str.__str__(self),))
",
                Some(&globals),
                None,
            )
            .ok()?;
            Some(globals.get_item("KeyText").ok()??.unbind())
        });
        Some(printed.as_ref()?.bind(py).call1((&text,)).ok()?.unbind())
    });
    match key {
        Some(key) => pyo3::exceptions::PyKeyError::new_err((key,)),
        None => pyo3::exceptions::PyKeyError::new_err(text),
    }
}

/// The native module, kept so `error()` can name `_unpickled_error` for pickle.
static NATIVE: pyo3::sync::PyOnceLock<Py<PyModule>> = pyo3::sync::PyOnceLock::new();

/// What unpickling (or copying) an error of an original class calls: the error `error()` raises
/// for `kind: text`.
#[pyfunction]
#[pyo3(name = "_unpickled_error")]
fn unpickled_error(py: Python<'_>, kind: &str, text: &str) -> Py<PyAny> {
    error(format!("{kind}: {text}"))
        .value(py)
        .clone()
        .into_any()
        .unbind()
}

mod py_str {
    use pyo3::prelude::*;
    use pyo3::types::PyString;

    fn lone(obj: &Bound<'_, PyAny>) -> bool {
        obj.is_instance_of::<PyString>() && obj.extract::<String>().is_err()
    }

    fn refused(name: &str) -> PyErr {
        pyo3::exceptions::PyTypeError::new_err(format!(
            "argument '{name}': str holds a lone surrogate, which a Rust String cannot hold"
        ))
    }

    #[allow(dead_code)]
    fn one(obj: &Bound<'_, PyAny>, name: &str) -> PyResult<String> {
        obj.extract::<String>()
            .map_err(|e| if lone(obj) { refused(name) } else { e })
    }

    #[allow(dead_code)]
    fn optional(obj: &Bound<'_, PyAny>, name: &str) -> PyResult<Option<String>> {
        if obj.is_none() {
            Ok(None)
        } else {
            one(obj, name).map(Some)
        }
    }

    #[allow(dead_code)]
    fn list(obj: &Bound<'_, PyAny>, name: &str) -> PyResult<Vec<String>> {
        obj.extract::<Vec<String>>().map_err(|e| {
            let holds_lone = !obj.is_instance_of::<PyString>()
                && obj
                    .try_iter()
                    .is_ok_and(|items| items.flatten().any(|x| lone(&x)));
            if holds_lone { refused(name) } else { e }
        })
    }

    pub fn list_actions(obj: &Bound<'_, PyAny>) -> PyResult<Vec<String>> {
        list(obj, "actions")
    }

    pub fn one_active_tab(obj: &Bound<'_, PyAny>) -> PyResult<String> {
        one(obj, "active_tab")
    }

    pub fn one_author(obj: &Bound<'_, PyAny>) -> PyResult<String> {
        one(obj, "author")
    }

    pub fn one_brief(obj: &Bound<'_, PyAny>) -> PyResult<String> {
        one(obj, "brief")
    }

    pub fn one_code(obj: &Bound<'_, PyAny>) -> PyResult<String> {
        one(obj, "code")
    }

    pub fn one_content(obj: &Bound<'_, PyAny>) -> PyResult<String> {
        one(obj, "content")
    }

    pub fn one_export_dir(obj: &Bound<'_, PyAny>) -> PyResult<String> {
        one(obj, "export_dir")
    }

    pub fn one_gate(obj: &Bound<'_, PyAny>) -> PyResult<String> {
        one(obj, "gate")
    }

    pub fn one_genre(obj: &Bound<'_, PyAny>) -> PyResult<String> {
        one(obj, "genre")
    }

    pub fn one_key(obj: &Bound<'_, PyAny>) -> PyResult<String> {
        one(obj, "key")
    }

    pub fn one_license(obj: &Bound<'_, PyAny>) -> PyResult<String> {
        one(obj, "license")
    }

    pub fn one_model(obj: &Bound<'_, PyAny>) -> PyResult<String> {
        one(obj, "model")
    }

    pub fn one_name(obj: &Bound<'_, PyAny>) -> PyResult<String> {
        one(obj, "name")
    }

    pub fn one_notes(obj: &Bound<'_, PyAny>) -> PyResult<String> {
        one(obj, "notes")
    }

    pub fn one_origin(obj: &Bound<'_, PyAny>) -> PyResult<String> {
        one(obj, "origin")
    }

    pub fn one_prompt(obj: &Bound<'_, PyAny>) -> PyResult<String> {
        one(obj, "prompt")
    }

    pub fn one_reply(obj: &Bound<'_, PyAny>) -> PyResult<String> {
        one(obj, "reply")
    }

    pub fn one_scene_name(obj: &Bound<'_, PyAny>) -> PyResult<String> {
        one(obj, "scene_name")
    }

    pub fn one_source(obj: &Bound<'_, PyAny>) -> PyResult<String> {
        one(obj, "source")
    }

    pub fn one_target(obj: &Bound<'_, PyAny>) -> PyResult<String> {
        one(obj, "target")
    }

    pub fn one_text(obj: &Bound<'_, PyAny>) -> PyResult<String> {
        one(obj, "text")
    }

    pub fn one_user_text(obj: &Bound<'_, PyAny>) -> PyResult<String> {
        one(obj, "user_text")
    }

    pub fn optional_genre(obj: &Bound<'_, PyAny>) -> PyResult<Option<String>> {
        optional(obj, "genre")
    }

    pub fn optional_persona(obj: &Bound<'_, PyAny>) -> PyResult<Option<String>> {
        optional(obj, "persona")
    }
}

fn design_dir_inner() -> Result<std::path::PathBuf, String> {
    let out = port::design_dir()?;
    Ok(out)
}

/// `design_dir`.
#[pyfunction]
#[pyo3(name = "design_dir", signature = ())]
fn design_dir_py(py: Python<'_>) -> PyResult<Py<PyAny>> {
    design_dir_inner()
        .map_err(crate::error)
        .and_then(|v| crate::pyconv::ToPy::into_py(v, py))
}

fn load_kit_settings_inner() -> Result<serde_json::Value, String> {
    let out = port::load_kit_settings()?;
    Ok(out)
}

/// `load_kit_settings`.
#[pyfunction]
#[pyo3(name = "load_kit_settings", signature = ())]
fn load_kit_settings_py(py: Python<'_>) -> PyResult<Py<PyAny>> {
    load_kit_settings_inner()
        .map_err(crate::error)
        .and_then(|v| crate::pyconv::ToPy::into_py(v, py))
}

fn save_kit_settings_inner(
    genre: Option<String>,
    persona: Option<String>,
    review_gate: Option<bool>,
) -> Result<serde_json::Value, String> {
    let out = port::save_kit_settings(genre, persona, review_gate)?;
    Ok(out)
}

/// `save_kit_settings`.
#[pyfunction]
#[pyo3(name = "save_kit_settings", signature = (genre=None, persona=None, review_gate=None))]
fn save_kit_settings_py(
    py: Python<'_>,
    #[pyo3(from_py_with = crate::py_str::optional_genre)] genre: Option<String>,
    #[pyo3(from_py_with = crate::py_str::optional_persona)] persona: Option<String>,
    review_gate: Option<bool>,
) -> PyResult<Py<PyAny>> {
    save_kit_settings_inner(genre, persona, review_gate)
        .map_err(crate::error)
        .and_then(|v| crate::pyconv::ToPy::into_py(v, py))
}

fn list_templates_inner() -> Result<serde_json::Value, String> {
    let out = port::list_templates()?;
    Ok(out)
}

/// `list_templates`.
#[pyfunction]
#[pyo3(name = "list_templates", signature = ())]
fn list_templates_py(py: Python<'_>) -> PyResult<Py<PyAny>> {
    list_templates_inner()
        .map_err(crate::error)
        .and_then(|v| crate::pyconv::ToPy::into_py(v, py))
}

fn list_docs_inner() -> Result<Vec<serde_json::Value>, String> {
    let out = port::list_docs()?;
    Ok(out)
}

/// `list_docs`.
#[pyfunction]
#[pyo3(name = "list_docs", signature = ())]
fn list_docs_py(py: Python<'_>) -> PyResult<Py<PyAny>> {
    list_docs_inner()
        .map_err(crate::error)
        .and_then(|v| crate::pyconv::ToPy::into_py(v, py))
}

fn read_template_inner(name: String) -> Result<String, String> {
    let out = port::read_template(name)?;
    Ok(out)
}

/// `read_template`.
#[pyfunction]
#[pyo3(name = "read_template", signature = (name))]
fn read_template_py(
    #[pyo3(from_py_with = crate::py_str::one_name)] name: String,
) -> PyResult<String> {
    read_template_inner(name).map_err(crate::error)
}

fn read_doc_inner(name: String) -> Result<serde_json::Value, String> {
    let out = port::read_doc(name)?;
    Ok(out)
}

/// `read_doc`.
#[pyfunction]
#[pyo3(name = "read_doc", signature = (name))]
fn read_doc_py(
    py: Python<'_>,
    #[pyo3(from_py_with = crate::py_str::one_name)] name: String,
) -> PyResult<Py<PyAny>> {
    read_doc_inner(name)
        .map_err(crate::error)
        .and_then(|v| crate::pyconv::ToPy::into_py(v, py))
}

fn write_doc_inner(name: String, content: String) -> Result<serde_json::Value, String> {
    let out = port::write_doc(name, content)?;
    Ok(out)
}

/// `write_doc`.
#[pyfunction]
#[pyo3(name = "write_doc", signature = (name, content))]
fn write_doc_py(
    py: Python<'_>,
    #[pyo3(from_py_with = crate::py_str::one_name)] name: String,
    #[pyo3(from_py_with = crate::py_str::one_content)] content: String,
) -> PyResult<Py<PyAny>> {
    write_doc_inner(name, content)
        .map_err(crate::error)
        .and_then(|v| crate::pyconv::ToPy::into_py(v, py))
}

fn ai_fill_doc_inner(name: String, brief: String) -> Result<serde_json::Value, String> {
    let out = port::ai_fill_doc(name, brief)?;
    Ok(out)
}

/// `ai_fill_doc`.
#[pyfunction]
#[pyo3(name = "ai_fill_doc", signature = (name, brief=String::from("")))]
fn ai_fill_doc_py(
    py: Python<'_>,
    #[pyo3(from_py_with = crate::py_str::one_name)] name: String,
    #[pyo3(from_py_with = crate::py_str::one_brief)] brief: String,
) -> PyResult<Py<PyAny>> {
    ai_fill_doc_inner(name, brief)
        .map_err(crate::error)
        .and_then(|v| crate::pyconv::ToPy::into_py(v, py))
}

fn list_genres_inner() -> Result<Vec<String>, String> {
    let out = port::list_genres()?;
    Ok(out)
}

/// `list_genres`.
#[pyfunction]
#[pyo3(name = "list_genres", signature = ())]
fn list_genres_py() -> PyResult<Vec<String>> {
    list_genres_inner().map_err(crate::error)
}

fn detect_genre_inner(text: String) -> Result<Option<String>, String> {
    let out = port::detect_genre(text)?;
    Ok(out)
}

/// `detect_genre`.
#[pyfunction]
#[pyo3(name = "detect_genre", signature = (text))]
fn detect_genre_py(
    #[pyo3(from_py_with = crate::py_str::one_text)] text: String,
) -> PyResult<Option<String>> {
    detect_genre_inner(text).map_err(crate::error)
}

fn genre_sheet_inner(genre: String) -> Result<String, String> {
    let out = port::genre_sheet(genre)?;
    Ok(out)
}

/// `genre_sheet`.
#[pyfunction]
#[pyo3(name = "genre_sheet", signature = (genre))]
fn genre_sheet_py(
    #[pyo3(from_py_with = crate::py_str::one_genre)] genre: String,
) -> PyResult<String> {
    genre_sheet_inner(genre).map_err(crate::error)
}

fn list_personas_inner() -> Result<Vec<String>, String> {
    let out = port::list_personas()?;
    Ok(out)
}

/// `list_personas`.
#[pyfunction]
#[pyo3(name = "list_personas", signature = ())]
fn list_personas_py() -> PyResult<Vec<String>> {
    list_personas_inner().map_err(crate::error)
}

fn persona_text_inner(name: String) -> Result<String, String> {
    let out = port::persona_text(name)?;
    Ok(out)
}

/// `persona_text`.
#[pyfunction]
#[pyo3(name = "persona_text", signature = (name))]
fn persona_text_py(
    #[pyo3(from_py_with = crate::py_str::one_name)] name: String,
) -> PyResult<String> {
    persona_text_inner(name).map_err(crate::error)
}

fn list_workflows_inner() -> Result<Vec<serde_json::Value>, String> {
    let out = port::list_workflows()?;
    Ok(out)
}

/// `list_workflows`.
#[pyfunction]
#[pyo3(name = "list_workflows", signature = ())]
fn list_workflows_py(py: Python<'_>) -> PyResult<Py<PyAny>> {
    list_workflows_inner()
        .map_err(crate::error)
        .and_then(|v| crate::pyconv::ToPy::into_py(v, py))
}

fn workflow_text_inner(name: String) -> Result<String, String> {
    let out = port::workflow_text(name)?;
    Ok(out)
}

/// `workflow_text`.
#[pyfunction]
#[pyo3(name = "workflow_text", signature = (name))]
fn workflow_text_py(
    #[pyo3(from_py_with = crate::py_str::one_name)] name: String,
) -> PyResult<String> {
    workflow_text_inner(name).map_err(crate::error)
}

fn recovery_text_inner() -> Result<String, String> {
    let out = port::recovery_text()?;
    Ok(out)
}

/// `recovery_text`.
#[pyfunction]
#[pyo3(name = "recovery_text", signature = ())]
fn recovery_text_py() -> PyResult<String> {
    recovery_text_inner().map_err(crate::error)
}

fn kit_block_inner(
    messages: Bound<'_, PyAny>,
    active_tab: String,
    budget: i64,
) -> Result<String, String> {
    let messages: Vec<serde_json::Value> = crate::pyconv::FromPy::from_py(&messages)?;
    let out = port::kit_block(messages, active_tab, budget)?;
    Ok(out)
}

/// `kit_block`.
#[pyfunction]
#[pyo3(name = "kit_block", signature = (messages, active_tab=String::from(""), budget=6000))]
fn kit_block_py(
    messages: Bound<'_, PyAny>,
    #[pyo3(from_py_with = crate::py_str::one_active_tab)] active_tab: String,
    budget: i64,
) -> PyResult<String> {
    kit_block_inner(messages, active_tab, budget).map_err(crate::error)
}

fn pick_gate_inner(actions: Vec<String>) -> Result<String, String> {
    let out = port::pick_gate(actions)?;
    Ok(out)
}

/// `pick_gate`.
#[pyfunction]
#[pyo3(name = "pick_gate", signature = (actions))]
fn pick_gate_py(
    #[pyo3(from_py_with = crate::py_str::list_actions)] actions: Vec<String>,
) -> PyResult<String> {
    pick_gate_inner(actions).map_err(crate::error)
}

fn gate_prompt_inner(gate: String) -> Result<String, String> {
    let out = port::gate_prompt(gate)?;
    Ok(out)
}

/// `gate_prompt`.
#[pyfunction]
#[pyo3(name = "gate_prompt", signature = (gate))]
fn gate_prompt_py(
    #[pyo3(from_py_with = crate::py_str::one_gate)] gate: String,
) -> PyResult<String> {
    gate_prompt_inner(gate).map_err(crate::error)
}

fn parse_verdict_inner(text: String) -> Result<String, String> {
    let out = port::parse_verdict(text)?;
    Ok(out)
}

/// `parse_verdict`.
#[pyfunction]
#[pyo3(name = "parse_verdict", signature = (text))]
fn parse_verdict_py(
    #[pyo3(from_py_with = crate::py_str::one_text)] text: String,
) -> PyResult<String> {
    parse_verdict_inner(text).map_err(crate::error)
}

fn run_review_gate_inner(
    user_text: String,
    results: Bound<'_, PyAny>,
    reply: String,
) -> Result<Option<serde_json::Value>, String> {
    let results: Vec<serde_json::Value> = crate::pyconv::FromPy::from_py(&results)?;
    let out = port::run_review_gate(user_text, results, reply)?;
    Ok(out)
}

/// `run_review_gate`.
#[pyfunction]
#[pyo3(name = "run_review_gate", signature = (user_text, results, reply))]
fn run_review_gate_py(
    py: Python<'_>,
    #[pyo3(from_py_with = crate::py_str::one_user_text)] user_text: String,
    results: Bound<'_, PyAny>,
    #[pyo3(from_py_with = crate::py_str::one_reply)] reply: String,
) -> PyResult<Py<PyAny>> {
    run_review_gate_inner(user_text, results, reply)
        .map_err(crate::error)
        .and_then(|v| crate::pyconv::ToPy::into_py(v, py))
}

fn lua_rule_warnings_inner(code: String) -> Result<Vec<String>, String> {
    let out = port::lua_rule_warnings(code)?;
    Ok(out)
}

/// `lua_rule_warnings`.
#[pyfunction]
#[pyo3(name = "lua_rule_warnings", signature = (code))]
fn lua_rule_warnings_py(
    #[pyo3(from_py_with = crate::py_str::one_code)] code: String,
) -> PyResult<Vec<String>> {
    lua_rule_warnings_inner(code).map_err(crate::error)
}

fn load_provenance_inner() -> Result<serde_json::Value, String> {
    let out = port::load_provenance()?;
    Ok(out)
}

/// `load_provenance`.
#[pyfunction]
#[pyo3(name = "load_provenance", signature = ())]
fn load_provenance_py(py: Python<'_>) -> PyResult<Py<PyAny>> {
    load_provenance_inner()
        .map_err(crate::error)
        .and_then(|v| crate::pyconv::ToPy::into_py(v, py))
}

fn record_provenance_inner(
    key: String,
    source: String,
    license: String,
    author: String,
    origin: String,
    prompt: String,
    model: String,
    files: Option<Bound<'_, PyAny>>,
    notes: String,
) -> Result<serde_json::Value, String> {
    let files: Option<Vec<String>> = match &files {
        None => None,
        Some(v) => Some(
            crate::pyconv::FromPy::from_py(v).map_err(|e| crate::pyconv::argument("files", e))?,
        ),
    };
    let out = port::record_provenance(
        key, source, license, author, origin, prompt, model, files, notes,
    )?;
    Ok(out)
}

/// `record_provenance`.
#[pyfunction]
#[pyo3(name = "record_provenance", signature = (key, source, *, license=String::from(""), author=String::from(""), origin=String::from(""), prompt=String::from(""), model=String::from(""), files=None, notes=String::from("")))]
fn record_provenance_py(
    py: Python<'_>,
    #[pyo3(from_py_with = crate::py_str::one_key)] key: String,
    #[pyo3(from_py_with = crate::py_str::one_source)] source: String,
    #[pyo3(from_py_with = crate::py_str::one_license)] license: String,
    #[pyo3(from_py_with = crate::py_str::one_author)] author: String,
    #[pyo3(from_py_with = crate::py_str::one_origin)] origin: String,
    #[pyo3(from_py_with = crate::py_str::one_prompt)] prompt: String,
    #[pyo3(from_py_with = crate::py_str::one_model)] model: String,
    files: Option<Bound<'_, PyAny>>,
    #[pyo3(from_py_with = crate::py_str::one_notes)] notes: String,
) -> PyResult<Py<PyAny>> {
    record_provenance_inner(
        key, source, license, author, origin, prompt, model, files, notes,
    )
    .map_err(crate::error)
    .and_then(|v| crate::pyconv::ToPy::into_py(v, py))
}

fn glb_stats_inner(path: Bound<'_, PyAny>) -> Result<serde_json::Value, String> {
    let path: std::path::PathBuf = crate::pyconv::FromPy::from_py(&path)?;
    let out = port::glb_stats(path)?;
    Ok(out)
}

/// `glb_stats`.
#[pyfunction]
#[pyo3(name = "glb_stats", signature = (path))]
fn glb_stats_py(py: Python<'_>, path: Bound<'_, PyAny>) -> PyResult<Py<PyAny>> {
    glb_stats_inner(path)
        .map_err(crate::error)
        .and_then(|v| crate::pyconv::ToPy::into_py(v, py))
}

fn validate_assets_inner(limits: Option<Bound<'_, PyAny>>) -> Result<serde_json::Value, String> {
    let limits: Option<serde_json::Value> = match &limits {
        None => None,
        Some(v) => Some(crate::pyconv::FromPy::from_py(v)?),
    };
    let out = port::validate_assets(limits)?;
    Ok(out)
}

/// `validate_assets`.
#[pyfunction]
#[pyo3(name = "validate_assets", signature = (limits=None))]
fn validate_assets_py(py: Python<'_>, limits: Option<Bound<'_, PyAny>>) -> PyResult<Py<PyAny>> {
    validate_assets_inner(limits)
        .map_err(crate::error)
        .and_then(|v| crate::pyconv::ToPy::into_py(v, py))
}

fn release_checklist_inner(target: String) -> Result<serde_json::Value, String> {
    let out = port::release_checklist(target)?;
    Ok(out)
}

/// `release_checklist`.
#[pyfunction]
#[pyo3(name = "release_checklist", signature = (target=String::from("itch")))]
fn release_checklist_py(
    py: Python<'_>,
    #[pyo3(from_py_with = crate::py_str::one_target)] target: String,
) -> PyResult<Py<PyAny>> {
    release_checklist_inner(target)
        .map_err(crate::error)
        .and_then(|v| crate::pyconv::ToPy::into_py(v, py))
}

fn make_itch_zip_inner(export_dir: String) -> Result<serde_json::Value, String> {
    let out = port::make_itch_zip(export_dir)?;
    Ok(out)
}

/// `make_itch_zip`.
#[pyfunction]
#[pyo3(name = "make_itch_zip", signature = (export_dir))]
fn make_itch_zip_py(
    py: Python<'_>,
    #[pyo3(from_py_with = crate::py_str::one_export_dir)] export_dir: String,
) -> PyResult<Py<PyAny>> {
    make_itch_zip_inner(export_dir)
        .map_err(crate::error)
        .and_then(|v| crate::pyconv::ToPy::into_py(v, py))
}

fn playtest_check_inner(
    scene_name: String,
    presses: Option<Bound<'_, PyAny>>,
    frames: i64,
) -> Result<serde_json::Value, String> {
    let presses: Option<Vec<String>> = match &presses {
        None => None,
        Some(v) => Some(
            crate::pyconv::FromPy::from_py(v).map_err(|e| crate::pyconv::argument("presses", e))?,
        ),
    };
    let out = port::playtest_check(scene_name, presses, frames)?;
    Ok(out)
}

/// `playtest_check`.
#[pyfunction]
#[pyo3(name = "playtest_check", signature = (scene_name=String::from(""), presses=None, frames=240))]
fn playtest_check_py(
    py: Python<'_>,
    #[pyo3(from_py_with = crate::py_str::one_scene_name)] scene_name: String,
    presses: Option<Bound<'_, PyAny>>,
    frames: i64,
) -> PyResult<Py<PyAny>> {
    playtest_check_inner(scene_name, presses, frames)
        .map_err(crate::error)
        .and_then(|v| crate::pyconv::ToPy::into_py(v, py))
}

fn playtest_web_inner(export_dir: String, wait_ms: i64) -> Result<serde_json::Value, String> {
    let out = port::playtest_web(export_dir, wait_ms)?;
    Ok(out)
}

/// `playtest_web`.
#[pyfunction]
#[pyo3(name = "playtest_web", signature = (export_dir, wait_ms=8000))]
fn playtest_web_py(
    py: Python<'_>,
    #[pyo3(from_py_with = crate::py_str::one_export_dir)] export_dir: String,
    wait_ms: i64,
) -> PyResult<Py<PyAny>> {
    playtest_web_inner(export_dir, wait_ms)
        .map_err(crate::error)
        .and_then(|v| crate::pyconv::ToPy::into_py(v, py))
}

#[cfg(feature = "python-module")]
#[pymodule]
#[pyo3(name = "_native")]
fn native_module(m: &Bound<'_, PyModule>) -> PyResult<()> {
    let _ = crate::NATIVE.set(m.py(), m.clone().unbind());
    m.add_function(wrap_pyfunction!(crate::unpickled_error, m)?)?;
    m.add_function(wrap_pyfunction!(crate::design_dir_py, m)?)?;
    m.add_function(wrap_pyfunction!(crate::load_kit_settings_py, m)?)?;
    m.add_function(wrap_pyfunction!(crate::save_kit_settings_py, m)?)?;
    m.add_function(wrap_pyfunction!(crate::list_templates_py, m)?)?;
    m.add_function(wrap_pyfunction!(crate::list_docs_py, m)?)?;
    m.add_function(wrap_pyfunction!(crate::read_template_py, m)?)?;
    m.add_function(wrap_pyfunction!(crate::read_doc_py, m)?)?;
    m.add_function(wrap_pyfunction!(crate::write_doc_py, m)?)?;
    m.add_function(wrap_pyfunction!(crate::ai_fill_doc_py, m)?)?;
    m.add_function(wrap_pyfunction!(crate::list_genres_py, m)?)?;
    m.add_function(wrap_pyfunction!(crate::detect_genre_py, m)?)?;
    m.add_function(wrap_pyfunction!(crate::genre_sheet_py, m)?)?;
    m.add_function(wrap_pyfunction!(crate::list_personas_py, m)?)?;
    m.add_function(wrap_pyfunction!(crate::persona_text_py, m)?)?;
    m.add_function(wrap_pyfunction!(crate::list_workflows_py, m)?)?;
    m.add_function(wrap_pyfunction!(crate::workflow_text_py, m)?)?;
    m.add_function(wrap_pyfunction!(crate::recovery_text_py, m)?)?;
    m.add_function(wrap_pyfunction!(crate::kit_block_py, m)?)?;
    m.add_function(wrap_pyfunction!(crate::pick_gate_py, m)?)?;
    m.add_function(wrap_pyfunction!(crate::gate_prompt_py, m)?)?;
    m.add_function(wrap_pyfunction!(crate::parse_verdict_py, m)?)?;
    m.add_function(wrap_pyfunction!(crate::run_review_gate_py, m)?)?;
    m.add_function(wrap_pyfunction!(crate::lua_rule_warnings_py, m)?)?;
    m.add_function(wrap_pyfunction!(crate::load_provenance_py, m)?)?;
    m.add_function(wrap_pyfunction!(crate::record_provenance_py, m)?)?;
    m.add_function(wrap_pyfunction!(crate::glb_stats_py, m)?)?;
    m.add_function(wrap_pyfunction!(crate::validate_assets_py, m)?)?;
    m.add_function(wrap_pyfunction!(crate::release_checklist_py, m)?)?;
    m.add_function(wrap_pyfunction!(crate::make_itch_zip_py, m)?)?;
    m.add_function(wrap_pyfunction!(crate::playtest_check_py, m)?)?;
    m.add_function(wrap_pyfunction!(crate::playtest_web_py, m)?)?;
    Ok(())
}
