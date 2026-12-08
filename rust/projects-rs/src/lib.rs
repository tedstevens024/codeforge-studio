//! Python bindings for `generators/projects.py`: generated from the signatures in `port.rs` by rust-anything.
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

    pub fn one_engine_preset(obj: &Bound<'_, PyAny>) -> PyResult<String> {
        one(obj, "engine_preset")
    }

    pub fn one_label(obj: &Bound<'_, PyAny>) -> PyResult<String> {
        one(obj, "label")
    }

    pub fn one_name(obj: &Bound<'_, PyAny>) -> PyResult<String> {
        one(obj, "name")
    }

    pub fn one_project_id(obj: &Bound<'_, PyAny>) -> PyResult<String> {
        one(obj, "project_id")
    }

    pub fn one_ver_id(obj: &Bound<'_, PyAny>) -> PyResult<String> {
        one(obj, "ver_id")
    }
}

fn load_projects_inner() -> Result<serde_json::Value, String> {
    let out = port::load_projects()?;
    Ok(out)
}

/// `load_projects`.
#[pyfunction]
#[pyo3(name = "load_projects", signature = ())]
fn load_projects_py(py: Python<'_>) -> PyResult<Py<PyAny>> {
    load_projects_inner()
        .map_err(crate::error)
        .and_then(|v| crate::pyconv::ToPy::into_py(v, py))
}

fn save_projects_inner(data: Bound<'_, PyAny>) -> Result<serde_json::Value, String> {
    let data: serde_json::Value = crate::pyconv::FromPy::from_py(&data)?;
    let out = port::save_projects(data)?;
    Ok(out)
}

/// `save_projects`.
#[pyfunction]
#[pyo3(name = "save_projects", signature = (data))]
fn save_projects_py(py: Python<'_>, data: Bound<'_, PyAny>) -> PyResult<Py<PyAny>> {
    save_projects_inner(data)
        .map_err(crate::error)
        .and_then(|v| crate::pyconv::ToPy::into_py(v, py))
}

fn create_or_update_project_inner(
    project_id: String,
    name: String,
    style_bible: Option<Bound<'_, PyAny>>,
) -> Result<serde_json::Value, String> {
    let style_bible: Option<serde_json::Value> = match &style_bible {
        None => None,
        Some(v) => Some(crate::pyconv::FromPy::from_py(v)?),
    };
    let out = port::create_or_update_project(project_id, name, style_bible)?;
    Ok(out)
}

/// `create_or_update_project`.
#[pyfunction]
#[pyo3(name = "create_or_update_project", signature = (project_id, name, style_bible=None))]
fn create_or_update_project_py(
    py: Python<'_>,
    #[pyo3(from_py_with = crate::py_str::one_project_id)] project_id: String,
    #[pyo3(from_py_with = crate::py_str::one_name)] name: String,
    style_bible: Option<Bound<'_, PyAny>>,
) -> PyResult<Py<PyAny>> {
    create_or_update_project_inner(project_id, name, style_bible)
        .map_err(crate::error)
        .and_then(|v| crate::pyconv::ToPy::into_py(v, py))
}

fn snapshot_asset_version_inner(
    asset_dir: Bound<'_, PyAny>,
    label: String,
) -> Result<String, String> {
    let asset_dir: std::path::PathBuf = crate::pyconv::FromPy::from_py(&asset_dir)?;
    let out = port::snapshot_asset_version(asset_dir, label)?;
    Ok(out)
}

/// `snapshot_asset_version`.
#[pyfunction]
#[pyo3(name = "snapshot_asset_version", signature = (asset_dir, label=String::from("edit")))]
fn snapshot_asset_version_py(
    asset_dir: Bound<'_, PyAny>,
    #[pyo3(from_py_with = crate::py_str::one_label)] label: String,
) -> PyResult<String> {
    snapshot_asset_version_inner(asset_dir, label).map_err(crate::error)
}

fn list_asset_versions_inner(asset_dir: Bound<'_, PyAny>) -> Result<Vec<String>, String> {
    let asset_dir: std::path::PathBuf = crate::pyconv::FromPy::from_py(&asset_dir)?;
    let out = port::list_asset_versions(asset_dir)?;
    Ok(out)
}

/// `list_asset_versions`.
#[pyfunction]
#[pyo3(name = "list_asset_versions", signature = (asset_dir))]
fn list_asset_versions_py(asset_dir: Bound<'_, PyAny>) -> PyResult<Vec<String>> {
    list_asset_versions_inner(asset_dir).map_err(crate::error)
}

fn restore_asset_version_inner(
    asset_dir: Bound<'_, PyAny>,
    ver_id: String,
) -> Result<serde_json::Value, String> {
    let asset_dir: std::path::PathBuf = crate::pyconv::FromPy::from_py(&asset_dir)?;
    let out = port::restore_asset_version(asset_dir, ver_id)?;
    Ok(out)
}

/// `restore_asset_version`.
#[pyfunction]
#[pyo3(name = "restore_asset_version", signature = (asset_dir, ver_id))]
fn restore_asset_version_py(
    py: Python<'_>,
    asset_dir: Bound<'_, PyAny>,
    #[pyo3(from_py_with = crate::py_str::one_ver_id)] ver_id: String,
) -> PyResult<Py<PyAny>> {
    restore_asset_version_inner(asset_dir, ver_id)
        .map_err(crate::error)
        .and_then(|v| crate::pyconv::ToPy::into_py(v, py))
}

fn export_with_engine_preset_inner(
    asset_dir: Bound<'_, PyAny>,
    manifest: Bound<'_, PyAny>,
    dest_folder: Bound<'_, PyAny>,
    engine_preset: String,
) -> Result<serde_json::Value, String> {
    let asset_dir: std::path::PathBuf = crate::pyconv::FromPy::from_py(&asset_dir)?;
    let manifest: serde_json::Value = crate::pyconv::FromPy::from_py(&manifest)?;
    let dest_folder: std::path::PathBuf = crate::pyconv::FromPy::from_py(&dest_folder)?;
    let out = port::export_with_engine_preset(asset_dir, manifest, dest_folder, engine_preset)?;
    Ok(out)
}

/// `export_with_engine_preset`.
#[pyfunction]
#[pyo3(name = "export_with_engine_preset", signature = (asset_dir, manifest, dest_folder, engine_preset=String::from("raw")))]
fn export_with_engine_preset_py(
    py: Python<'_>,
    asset_dir: Bound<'_, PyAny>,
    manifest: Bound<'_, PyAny>,
    dest_folder: Bound<'_, PyAny>,
    #[pyo3(from_py_with = crate::py_str::one_engine_preset)] engine_preset: String,
) -> PyResult<Py<PyAny>> {
    export_with_engine_preset_inner(asset_dir, manifest, dest_folder, engine_preset)
        .map_err(crate::error)
        .and_then(|v| crate::pyconv::ToPy::into_py(v, py))
}

fn create_batch_zip_inner(
    asset_ids: Vec<String>,
    out_zip: Bound<'_, PyAny>,
    output_root: Option<Bound<'_, PyAny>>,
) -> Result<std::path::PathBuf, String> {
    let out_zip: std::path::PathBuf = crate::pyconv::FromPy::from_py(&out_zip)?;
    let output_root: Option<std::path::PathBuf> = match &output_root {
        None => None,
        Some(v) => Some(crate::pyconv::FromPy::from_py(v)?),
    };
    let out = port::create_batch_zip(asset_ids, out_zip, output_root)?;
    Ok(out)
}

/// `create_batch_zip`.
#[pyfunction]
#[pyo3(name = "create_batch_zip", signature = (asset_ids, out_zip, output_root=None))]
fn create_batch_zip_py(
    py: Python<'_>,
    #[pyo3(from_py_with = crate::py_str::list_asset_ids)] asset_ids: Vec<String>,
    out_zip: Bound<'_, PyAny>,
    #[pyo3(from_py_with = crate::pyconv::given)] output_root: Option<Bound<'_, PyAny>>,
) -> PyResult<Py<PyAny>> {
    create_batch_zip_inner(asset_ids, out_zip, output_root)
        .map_err(crate::error)
        .and_then(|v| crate::pyconv::ToPy::into_py(v, py))
}

fn export_codeforge_recipe_inner(
    asset_dir: Bound<'_, PyAny>,
    manifest: Bound<'_, PyAny>,
) -> Result<serde_json::Value, String> {
    let asset_dir: std::path::PathBuf = crate::pyconv::FromPy::from_py(&asset_dir)?;
    let manifest: serde_json::Value = crate::pyconv::FromPy::from_py(&manifest)?;
    let out = port::export_codeforge_recipe(asset_dir, manifest)?;
    Ok(out)
}

/// `export_codeforge_recipe`.
#[pyfunction]
#[pyo3(name = "export_codeforge_recipe", signature = (asset_dir, manifest))]
fn export_codeforge_recipe_py(
    py: Python<'_>,
    asset_dir: Bound<'_, PyAny>,
    manifest: Bound<'_, PyAny>,
) -> PyResult<Py<PyAny>> {
    export_codeforge_recipe_inner(asset_dir, manifest)
        .map_err(crate::error)
        .and_then(|v| crate::pyconv::ToPy::into_py(v, py))
}

#[cfg(feature = "python-module")]
#[pymodule]
#[pyo3(name = "_native")]
fn native_module(m: &Bound<'_, PyModule>) -> PyResult<()> {
    let _ = crate::NATIVE.set(m.py(), m.clone().unbind());
    m.add_function(wrap_pyfunction!(crate::unpickled_error, m)?)?;
    m.add_function(wrap_pyfunction!(crate::load_projects_py, m)?)?;
    m.add_function(wrap_pyfunction!(crate::save_projects_py, m)?)?;
    m.add_function(wrap_pyfunction!(crate::create_or_update_project_py, m)?)?;
    m.add_function(wrap_pyfunction!(crate::snapshot_asset_version_py, m)?)?;
    m.add_function(wrap_pyfunction!(crate::list_asset_versions_py, m)?)?;
    m.add_function(wrap_pyfunction!(crate::restore_asset_version_py, m)?)?;
    m.add_function(wrap_pyfunction!(crate::export_with_engine_preset_py, m)?)?;
    m.add_function(wrap_pyfunction!(crate::create_batch_zip_py, m)?)?;
    m.add_function(wrap_pyfunction!(crate::export_codeforge_recipe_py, m)?)?;
    Ok(())
}
