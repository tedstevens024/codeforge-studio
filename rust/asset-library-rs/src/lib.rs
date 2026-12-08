//! Python bindings for `generators/asset_library.py`: generated from the signatures in `port.rs` by rust-anything.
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

    pub fn list_asset_ids(obj: &Bound<'_, PyAny>) -> PyResult<Vec<String>> {
        list(obj, "asset_ids")
    }

    pub fn one_asset_id(obj: &Bound<'_, PyAny>) -> PyResult<String> {
        one(obj, "asset_id")
    }

    pub fn one_query(obj: &Bound<'_, PyAny>) -> PyResult<String> {
        one(obj, "query")
    }

    pub fn optional_category(obj: &Bound<'_, PyAny>) -> PyResult<Option<String>> {
        optional(obj, "category")
    }

    pub fn optional_project_id(obj: &Bound<'_, PyAny>) -> PyResult<Option<String>> {
        optional(obj, "project_id")
    }
}

fn compute_recipe_hash_inner(manifest: Bound<'_, PyAny>) -> Result<String, String> {
    let manifest: serde_json::Value = crate::pyconv::FromPy::from_py(&manifest)?;
    let out = port::compute_recipe_hash(manifest)?;
    Ok(out)
}

/// `compute_recipe_hash`.
#[pyfunction]
#[pyo3(name = "compute_recipe_hash", signature = (manifest))]
fn compute_recipe_hash_py(manifest: Bound<'_, PyAny>) -> PyResult<String> {
    compute_recipe_hash_inner(manifest).map_err(crate::error)
}

fn upsert_asset_index_inner(
    py: Python<'_>,
    manifest: Bound<'_, PyAny>,
    output_root: Option<Bound<'_, PyAny>>,
) -> Result<Py<PyAny>, String> {
    let mut manifest: serde_json::Value = crate::pyconv::FromPy::from_py(&manifest)?;
    let output_root: Option<std::path::PathBuf> = match &output_root {
        None => None,
        Some(v) => Some(crate::pyconv::FromPy::from_py(v)?),
    };
    let (ret, failure): (Py<PyAny>, Option<String>) =
        match port::upsert_asset_index(&mut manifest, output_root) {
            Ok(out) => (
                crate::pyconv::ToPy::into_py(out, py).map_err(|e| e.to_string())?,
                None,
            ),
            Err(e) => (py.None(), Some(e)),
        };
    let after: Vec<Py<PyAny>> =
        vec![crate::pyconv::ToPy::into_py(manifest, py).map_err(|e| e.to_string())?];
    let exception: Py<PyAny> = match failure {
        Some(e) => crate::error(e).into_value(py).into_any(),
        None => py.None(),
    };
    let items = [
        ret,
        pyo3::types::PyList::new(py, after)
            .map_err(|e| e.to_string())?
            .into_any()
            .unbind(),
        pyo3::types::PyString::new(py, "").into_any().unbind(),
        exception,
    ];
    pyo3::types::PyTuple::new(py, items)
        .map(|t| t.into_any().unbind())
        .map_err(|e| e.to_string())
}

/// `upsert_asset_index`.
#[pyfunction]
#[pyo3(name = "upsert_asset_index", signature = (manifest, output_root=None))]
fn upsert_asset_index_py(
    py: Python<'_>,
    manifest: Bound<'_, PyAny>,
    output_root: Option<Bound<'_, PyAny>>,
) -> PyResult<Py<PyAny>> {
    upsert_asset_index_inner(py, manifest, output_root).map_err(crate::error)
}

fn rebuild_library_index_inner(
    output_root: Option<Bound<'_, PyAny>>,
) -> Result<serde_json::Value, String> {
    let output_root: Option<std::path::PathBuf> = match &output_root {
        None => None,
        Some(v) => Some(crate::pyconv::FromPy::from_py(v)?),
    };
    let out = port::rebuild_library_index(output_root)?;
    Ok(out)
}

/// `rebuild_library_index`.
#[pyfunction]
#[pyo3(name = "rebuild_library_index", signature = (output_root=None))]
fn rebuild_library_index_py(
    py: Python<'_>,
    output_root: Option<Bound<'_, PyAny>>,
) -> PyResult<Py<PyAny>> {
    rebuild_library_index_inner(output_root)
        .map_err(crate::error)
        .and_then(|v| crate::pyconv::ToPy::into_py(v, py))
}

fn search_library_inner(
    query: String,
    category: Option<String>,
    project_id: Option<String>,
    favorite_only: bool,
    limit: i64,
    output_root: Option<Bound<'_, PyAny>>,
) -> Result<Vec<serde_json::Value>, String> {
    let output_root: Option<std::path::PathBuf> = match &output_root {
        None => None,
        Some(v) => Some(crate::pyconv::FromPy::from_py(v)?),
    };
    let out = port::search_library(
        query,
        category,
        project_id,
        favorite_only,
        limit,
        output_root,
    )?;
    Ok(out)
}

/// `search_library`.
#[pyfunction]
#[pyo3(name = "search_library", signature = (query=String::from(""), category=None, project_id=None, favorite_only=false, limit=200, output_root=None))]
fn search_library_py(
    py: Python<'_>,
    #[pyo3(from_py_with = crate::py_str::one_query)] query: String,
    #[pyo3(from_py_with = crate::py_str::optional_category)] category: Option<String>,
    #[pyo3(from_py_with = crate::py_str::optional_project_id)] project_id: Option<String>,
    favorite_only: bool,
    limit: i64,
    output_root: Option<Bound<'_, PyAny>>,
) -> PyResult<Py<PyAny>> {
    search_library_inner(
        query,
        category,
        project_id,
        favorite_only,
        limit,
        output_root,
    )
    .map_err(crate::error)
    .and_then(|v| crate::pyconv::ToPy::into_py(v, py))
}

fn find_duplicate_groups_inner(
    output_root: Option<Bound<'_, PyAny>>,
) -> Result<Vec<serde_json::Value>, String> {
    let output_root: Option<std::path::PathBuf> = match &output_root {
        None => None,
        Some(v) => Some(crate::pyconv::FromPy::from_py(v)?),
    };
    let out = port::find_duplicate_groups(output_root)?;
    Ok(out)
}

/// `find_duplicate_groups`.
#[pyfunction]
#[pyo3(name = "find_duplicate_groups", signature = (output_root=None))]
fn find_duplicate_groups_py(
    py: Python<'_>,
    output_root: Option<Bound<'_, PyAny>>,
) -> PyResult<Py<PyAny>> {
    find_duplicate_groups_inner(output_root)
        .map_err(crate::error)
        .and_then(|v| crate::pyconv::ToPy::into_py(v, py))
}

fn duplicate_asset_inner(
    asset_id: String,
    output_root: Option<Bound<'_, PyAny>>,
) -> Result<serde_json::Value, String> {
    let output_root: Option<std::path::PathBuf> = match &output_root {
        None => None,
        Some(v) => Some(crate::pyconv::FromPy::from_py(v)?),
    };
    let out = port::duplicate_asset(asset_id, output_root)?;
    Ok(out)
}

/// `duplicate_asset`.
#[pyfunction]
#[pyo3(name = "duplicate_asset", signature = (asset_id, output_root=None))]
fn duplicate_asset_py(
    py: Python<'_>,
    #[pyo3(from_py_with = crate::py_str::one_asset_id)] asset_id: String,
    output_root: Option<Bound<'_, PyAny>>,
) -> PyResult<Py<PyAny>> {
    duplicate_asset_inner(asset_id, output_root)
        .map_err(crate::error)
        .and_then(|v| crate::pyconv::ToPy::into_py(v, py))
}

fn find_superseded_builds_inner(
    output_root: Option<Bound<'_, PyAny>>,
) -> Result<serde_json::Value, String> {
    let output_root: Option<std::path::PathBuf> = match &output_root {
        None => None,
        Some(v) => Some(crate::pyconv::FromPy::from_py(v)?),
    };
    let out = port::find_superseded_builds(output_root)?;
    Ok(out)
}

/// `find_superseded_builds`.
#[pyfunction]
#[pyo3(name = "find_superseded_builds", signature = (output_root=None))]
fn find_superseded_builds_py(
    py: Python<'_>,
    output_root: Option<Bound<'_, PyAny>>,
) -> PyResult<Py<PyAny>> {
    find_superseded_builds_inner(output_root)
        .map_err(crate::error)
        .and_then(|v| crate::pyconv::ToPy::into_py(v, py))
}

fn archive_assets_inner(
    asset_ids: Vec<String>,
    output_root: Option<Bound<'_, PyAny>>,
) -> Result<serde_json::Value, String> {
    let output_root: Option<std::path::PathBuf> = match &output_root {
        None => None,
        Some(v) => Some(crate::pyconv::FromPy::from_py(v)?),
    };
    let out = port::archive_assets(asset_ids, output_root)?;
    Ok(out)
}

/// `archive_assets`.
#[pyfunction]
#[pyo3(name = "archive_assets", signature = (asset_ids, output_root=None))]
fn archive_assets_py(
    py: Python<'_>,
    #[pyo3(from_py_with = crate::py_str::list_asset_ids)] asset_ids: Vec<String>,
    output_root: Option<Bound<'_, PyAny>>,
) -> PyResult<Py<PyAny>> {
    archive_assets_inner(asset_ids, output_root)
        .map_err(crate::error)
        .and_then(|v| crate::pyconv::ToPy::into_py(v, py))
}

#[cfg(feature = "python-module")]
#[pymodule]
#[pyo3(name = "_native")]
fn native_module(m: &Bound<'_, PyModule>) -> PyResult<()> {
    let _ = crate::NATIVE.set(m.py(), m.clone().unbind());
    m.add_function(wrap_pyfunction!(crate::unpickled_error, m)?)?;
    m.add_function(wrap_pyfunction!(crate::compute_recipe_hash_py, m)?)?;
    m.add_function(wrap_pyfunction!(crate::upsert_asset_index_py, m)?)?;
    m.add_function(wrap_pyfunction!(crate::rebuild_library_index_py, m)?)?;
    m.add_function(wrap_pyfunction!(crate::search_library_py, m)?)?;
    m.add_function(wrap_pyfunction!(crate::find_duplicate_groups_py, m)?)?;
    m.add_function(wrap_pyfunction!(crate::duplicate_asset_py, m)?)?;
    m.add_function(wrap_pyfunction!(crate::find_superseded_builds_py, m)?)?;
    m.add_function(wrap_pyfunction!(crate::archive_assets_py, m)?)?;
    Ok(())
}
