//! Python bindings for `generators/level_studio.py`: generated from the signatures in `port.rs` by rust-anything.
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

    pub fn one_dest_folder(obj: &Bound<'_, PyAny>) -> PyResult<String> {
        one(obj, "dest_folder")
    }

    pub fn one_folder(obj: &Bound<'_, PyAny>) -> PyResult<String> {
        one(obj, "folder")
    }

    pub fn one_game_folder(obj: &Bound<'_, PyAny>) -> PyResult<String> {
        one(obj, "game_folder")
    }

    pub fn one_mode(obj: &Bound<'_, PyAny>) -> PyResult<String> {
        one(obj, "mode")
    }

    pub fn one_name(obj: &Bound<'_, PyAny>) -> PyResult<String> {
        one(obj, "name")
    }

    pub fn one_new_name(obj: &Bound<'_, PyAny>) -> PyResult<String> {
        one(obj, "new_name")
    }

    pub fn one_rel(obj: &Bound<'_, PyAny>) -> PyResult<String> {
        one(obj, "rel")
    }

    pub fn one_template(obj: &Bound<'_, PyAny>) -> PyResult<String> {
        one(obj, "template")
    }

    pub fn one_theme(obj: &Bound<'_, PyAny>) -> PyResult<String> {
        one(obj, "theme")
    }

    pub fn one_url(obj: &Bound<'_, PyAny>) -> PyResult<String> {
        one(obj, "url")
    }
}

fn safe_level_name_inner(name: String) -> Result<String, String> {
    let out = port::safe_level_name(name)?;
    Ok(out)
}

/// `safe_level_name`.
#[pyfunction]
#[pyo3(name = "safe_level_name", signature = (name))]
fn safe_level_name_py(
    #[pyo3(from_py_with = crate::py_str::one_name)] name: String,
) -> PyResult<String> {
    safe_level_name_inner(name).map_err(crate::error)
}

fn blank_level_inner(name: String, mode: String) -> Result<serde_json::Value, String> {
    let out = port::blank_level(name, mode)?;
    Ok(out)
}

/// `blank_level`.
#[pyfunction]
#[pyo3(name = "blank_level", signature = (name, mode=String::from("zombies")))]
fn blank_level_py(
    py: Python<'_>,
    #[pyo3(from_py_with = crate::py_str::one_name)] name: String,
    #[pyo3(from_py_with = crate::py_str::one_mode)] mode: String,
) -> PyResult<Py<PyAny>> {
    blank_level_inner(name, mode)
        .map_err(crate::error)
        .and_then(|v| crate::pyconv::ToPy::into_py(v, py))
}

fn normalize_level_inner(data: Bound<'_, PyAny>) -> Result<serde_json::Value, String> {
    let data: serde_json::Value = crate::pyconv::FromPy::from_py(&data)?;
    let out = port::normalize_level(data)?;
    Ok(out)
}

/// `normalize_level`.
#[pyfunction]
#[pyo3(name = "normalize_level", signature = (data))]
fn normalize_level_py(py: Python<'_>, data: Bound<'_, PyAny>) -> PyResult<Py<PyAny>> {
    normalize_level_inner(data)
        .map_err(crate::error)
        .and_then(|v| crate::pyconv::ToPy::into_py(v, py))
}

fn load_level_inner(name: String) -> Result<serde_json::Value, String> {
    let out = port::load_level(name)?;
    Ok(out)
}

/// `load_level`.
#[pyfunction]
#[pyo3(name = "load_level", signature = (name))]
fn load_level_py(
    py: Python<'_>,
    #[pyo3(from_py_with = crate::py_str::one_name)] name: String,
) -> PyResult<Py<PyAny>> {
    load_level_inner(name)
        .map_err(crate::error)
        .and_then(|v| crate::pyconv::ToPy::into_py(v, py))
}

fn save_level_inner(name: String, data: Bound<'_, PyAny>) -> Result<serde_json::Value, String> {
    let data: serde_json::Value = crate::pyconv::FromPy::from_py(&data)?;
    let out = port::save_level(name, data)?;
    Ok(out)
}

/// `save_level`.
#[pyfunction]
#[pyo3(name = "save_level", signature = (name, data))]
fn save_level_py(
    py: Python<'_>,
    #[pyo3(from_py_with = crate::py_str::one_name)] name: String,
    data: Bound<'_, PyAny>,
) -> PyResult<Py<PyAny>> {
    save_level_inner(name, data)
        .map_err(crate::error)
        .and_then(|v| crate::pyconv::ToPy::into_py(v, py))
}

fn delete_level_inner(name: String) -> Result<serde_json::Value, String> {
    let out = port::delete_level(name)?;
    Ok(out)
}

/// `delete_level`.
#[pyfunction]
#[pyo3(name = "delete_level", signature = (name))]
fn delete_level_py(
    py: Python<'_>,
    #[pyo3(from_py_with = crate::py_str::one_name)] name: String,
) -> PyResult<Py<PyAny>> {
    delete_level_inner(name)
        .map_err(crate::error)
        .and_then(|v| crate::pyconv::ToPy::into_py(v, py))
}

fn duplicate_level_inner(name: String, new_name: String) -> Result<serde_json::Value, String> {
    let out = port::duplicate_level(name, new_name)?;
    Ok(out)
}

/// `duplicate_level`.
#[pyfunction]
#[pyo3(name = "duplicate_level", signature = (name, new_name))]
fn duplicate_level_py(
    py: Python<'_>,
    #[pyo3(from_py_with = crate::py_str::one_name)] name: String,
    #[pyo3(from_py_with = crate::py_str::one_new_name)] new_name: String,
) -> PyResult<Py<PyAny>> {
    duplicate_level_inner(name, new_name)
        .map_err(crate::error)
        .and_then(|v| crate::pyconv::ToPy::into_py(v, py))
}

fn validate_level_inner(lv: Bound<'_, PyAny>) -> Result<Vec<serde_json::Value>, String> {
    let lv: serde_json::Value = crate::pyconv::FromPy::from_py(&lv)?;
    let out = port::validate_level(lv)?;
    Ok(out)
}

/// `validate_level`.
#[pyfunction]
#[pyo3(name = "validate_level", signature = (lv))]
fn validate_level_py(py: Python<'_>, lv: Bound<'_, PyAny>) -> PyResult<Py<PyAny>> {
    validate_level_inner(lv)
        .map_err(crate::error)
        .and_then(|v| crate::pyconv::ToPy::into_py(v, py))
}

fn list_asset_sources_inner() -> Result<Vec<String>, String> {
    let out = port::list_asset_sources()?;
    Ok(out)
}

/// `list_asset_sources`.
#[pyfunction]
#[pyo3(name = "list_asset_sources", signature = ())]
fn list_asset_sources_py() -> PyResult<Vec<String>> {
    list_asset_sources_inner().map_err(crate::error)
}

fn add_asset_source_inner(folder: String) -> Result<Vec<String>, String> {
    let out = port::add_asset_source(folder)?;
    Ok(out)
}

/// `add_asset_source`.
#[pyfunction]
#[pyo3(name = "add_asset_source", signature = (folder))]
fn add_asset_source_py(
    #[pyo3(from_py_with = crate::py_str::one_folder)] folder: String,
) -> PyResult<Vec<String>> {
    add_asset_source_inner(folder).map_err(crate::error)
}

fn remove_asset_source_inner(folder: String) -> Result<Vec<String>, String> {
    let out = port::remove_asset_source(folder)?;
    Ok(out)
}

/// `remove_asset_source`.
#[pyfunction]
#[pyo3(name = "remove_asset_source", signature = (folder))]
fn remove_asset_source_py(
    #[pyo3(from_py_with = crate::py_str::one_folder)] folder: String,
) -> PyResult<Vec<String>> {
    remove_asset_source_inner(folder).map_err(crate::error)
}

fn resolve_source_file_inner(src_index: i64, rel: String) -> Result<std::path::PathBuf, String> {
    let out = port::resolve_source_file(src_index, rel)?;
    Ok(out)
}

/// `resolve_source_file`.
#[pyfunction]
#[pyo3(name = "resolve_source_file", signature = (src_index, rel))]
fn resolve_source_file_py(
    py: Python<'_>,
    src_index: i64,
    #[pyo3(from_py_with = crate::py_str::one_rel)] rel: String,
) -> PyResult<Py<PyAny>> {
    resolve_source_file_inner(src_index, rel)
        .map_err(crate::error)
        .and_then(|v| crate::pyconv::ToPy::into_py(v, py))
}

fn glb_clip_names_inner(path: Bound<'_, PyAny>) -> Result<Vec<String>, String> {
    let path: std::path::PathBuf = crate::pyconv::FromPy::from_py(&path)?;
    let out = port::glb_clip_names(path)?;
    Ok(out)
}

/// `glb_clip_names`.
#[pyfunction]
#[pyo3(name = "glb_clip_names", signature = (path))]
fn glb_clip_names_py(path: Bound<'_, PyAny>) -> PyResult<Vec<String>> {
    glb_clip_names_inner(path).map_err(crate::error)
}

fn asset_catalog_inner(output_dir: Bound<'_, PyAny>) -> Result<serde_json::Value, String> {
    let output_dir: std::path::PathBuf = crate::pyconv::FromPy::from_py(&output_dir)?;
    let out = port::asset_catalog(output_dir)?;
    Ok(out)
}

/// `asset_catalog`.
#[pyfunction]
#[pyo3(name = "asset_catalog", signature = (output_dir))]
fn asset_catalog_py(py: Python<'_>, output_dir: Bound<'_, PyAny>) -> PyResult<Py<PyAny>> {
    asset_catalog_inner(output_dir)
        .map_err(crate::error)
        .and_then(|v| crate::pyconv::ToPy::into_py(v, py))
}

fn build_auto_map_inner(
    name: String,
    rooms: i64,
    theme: String,
    seed: Option<i64>,
    catalog: Option<Bound<'_, PyAny>>,
) -> Result<serde_json::Value, String> {
    let catalog: Option<serde_json::Value> = match &catalog {
        None => None,
        Some(v) => Some(crate::pyconv::FromPy::from_py(v)?),
    };
    let out = port::build_auto_map(name, rooms, theme, seed, catalog)?;
    Ok(out)
}

/// `build_auto_map`.
#[pyfunction]
#[pyo3(name = "build_auto_map", signature = (name, rooms=4, theme=String::from("abandoned town"), seed=None, catalog=None))]
fn build_auto_map_py(
    py: Python<'_>,
    #[pyo3(from_py_with = crate::py_str::one_name)] name: String,
    rooms: i64,
    #[pyo3(from_py_with = crate::py_str::one_theme)] theme: String,
    seed: Option<i64>,
    catalog: Option<Bound<'_, PyAny>>,
) -> PyResult<Py<PyAny>> {
    build_auto_map_inner(name, rooms, theme, seed, catalog)
        .map_err(crate::error)
        .and_then(|v| crate::pyconv::ToPy::into_py(v, py))
}

fn new_level_inner(
    template: String,
    name: String,
    theme: String,
    rooms: i64,
    seed: Option<i64>,
    catalog: Option<Bound<'_, PyAny>>,
) -> Result<serde_json::Value, String> {
    let catalog: Option<serde_json::Value> = match &catalog {
        None => None,
        Some(v) => Some(crate::pyconv::FromPy::from_py(v)?),
    };
    let out = port::new_level(template, name, theme, rooms, seed, catalog)?;
    Ok(out)
}

/// `new_level`.
#[pyfunction]
#[pyo3(name = "new_level", signature = (template, name, theme=String::from(""), rooms=4, seed=None, catalog=None))]
fn new_level_py(
    py: Python<'_>,
    #[pyo3(from_py_with = crate::py_str::one_template)] template: String,
    #[pyo3(from_py_with = crate::py_str::one_name)] name: String,
    #[pyo3(from_py_with = crate::py_str::one_theme)] theme: String,
    rooms: i64,
    seed: Option<i64>,
    catalog: Option<Bound<'_, PyAny>>,
) -> PyResult<Py<PyAny>> {
    new_level_inner(template, name, theme, rooms, seed, catalog)
        .map_err(crate::error)
        .and_then(|v| crate::pyconv::ToPy::into_py(v, py))
}

fn resolve_asset_url_inner(
    url: String,
    output_dir: Bound<'_, PyAny>,
) -> Result<Option<std::path::PathBuf>, String> {
    let output_dir: std::path::PathBuf = crate::pyconv::FromPy::from_py(&output_dir)?;
    let out = port::resolve_asset_url(url, output_dir)?;
    Ok(out)
}

/// `resolve_asset_url`.
#[pyfunction]
#[pyo3(name = "resolve_asset_url", signature = (url, output_dir))]
fn resolve_asset_url_py(
    py: Python<'_>,
    #[pyo3(from_py_with = crate::py_str::one_url)] url: String,
    output_dir: Bound<'_, PyAny>,
) -> PyResult<Py<PyAny>> {
    resolve_asset_url_inner(url, output_dir)
        .map_err(crate::error)
        .and_then(|v| crate::pyconv::ToPy::into_py(v, py))
}

fn export_level_inner(
    name: String,
    dest_folder: String,
    output_dir: Bound<'_, PyAny>,
) -> Result<serde_json::Value, String> {
    let output_dir: std::path::PathBuf = crate::pyconv::FromPy::from_py(&output_dir)?;
    let out = port::export_level(name, dest_folder, output_dir)?;
    Ok(out)
}

/// `export_level`.
#[pyfunction]
#[pyo3(name = "export_level", signature = (name, dest_folder, output_dir))]
fn export_level_py(
    py: Python<'_>,
    #[pyo3(from_py_with = crate::py_str::one_name)] name: String,
    #[pyo3(from_py_with = crate::py_str::one_dest_folder)] dest_folder: String,
    output_dir: Bound<'_, PyAny>,
) -> PyResult<Py<PyAny>> {
    export_level_inner(name, dest_folder, output_dir)
        .map_err(crate::error)
        .and_then(|v| crate::pyconv::ToPy::into_py(v, py))
}

fn export_map_for_game_inner(
    name: String,
    game_folder: String,
    output_dir: Bound<'_, PyAny>,
) -> Result<serde_json::Value, String> {
    let output_dir: std::path::PathBuf = crate::pyconv::FromPy::from_py(&output_dir)?;
    let out = port::export_map_for_game(name, game_folder, output_dir)?;
    Ok(out)
}

/// `export_map_for_game`.
#[pyfunction]
#[pyo3(name = "export_map_for_game", signature = (name, game_folder, output_dir))]
fn export_map_for_game_py(
    py: Python<'_>,
    #[pyo3(from_py_with = crate::py_str::one_name)] name: String,
    #[pyo3(from_py_with = crate::py_str::one_game_folder)] game_folder: String,
    output_dir: Bound<'_, PyAny>,
) -> PyResult<Py<PyAny>> {
    export_map_for_game_inner(name, game_folder, output_dir)
        .map_err(crate::error)
        .and_then(|v| crate::pyconv::ToPy::into_py(v, py))
}

#[cfg(feature = "python-module")]
#[pymodule]
#[pyo3(name = "_native")]
fn native_module(m: &Bound<'_, PyModule>) -> PyResult<()> {
    let _ = crate::NATIVE.set(m.py(), m.clone().unbind());
    m.add_function(wrap_pyfunction!(crate::unpickled_error, m)?)?;
    m.add_function(wrap_pyfunction!(crate::safe_level_name_py, m)?)?;
    m.add_function(wrap_pyfunction!(crate::blank_level_py, m)?)?;
    m.add_function(wrap_pyfunction!(crate::normalize_level_py, m)?)?;
    m.add_function(wrap_pyfunction!(crate::load_level_py, m)?)?;
    m.add_function(wrap_pyfunction!(crate::save_level_py, m)?)?;
    m.add_function(wrap_pyfunction!(crate::delete_level_py, m)?)?;
    m.add_function(wrap_pyfunction!(crate::duplicate_level_py, m)?)?;
    m.add_function(wrap_pyfunction!(crate::validate_level_py, m)?)?;
    m.add_function(wrap_pyfunction!(crate::list_asset_sources_py, m)?)?;
    m.add_function(wrap_pyfunction!(crate::add_asset_source_py, m)?)?;
    m.add_function(wrap_pyfunction!(crate::remove_asset_source_py, m)?)?;
    m.add_function(wrap_pyfunction!(crate::resolve_source_file_py, m)?)?;
    m.add_function(wrap_pyfunction!(crate::glb_clip_names_py, m)?)?;
    m.add_function(wrap_pyfunction!(crate::asset_catalog_py, m)?)?;
    m.add_function(wrap_pyfunction!(crate::build_auto_map_py, m)?)?;
    m.add_function(wrap_pyfunction!(crate::new_level_py, m)?)?;
    m.add_function(wrap_pyfunction!(crate::resolve_asset_url_py, m)?)?;
    m.add_function(wrap_pyfunction!(crate::export_level_py, m)?)?;
    m.add_function(wrap_pyfunction!(crate::export_map_for_game_py, m)?)?;
    Ok(())
}
