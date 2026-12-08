//! Python bindings for `generators/engine_bridge.py`: generated from the signatures in `port.rs` by rust-anything.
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

    pub fn one_asset_id(obj: &Bound<'_, PyAny>) -> PyResult<String> {
        one(obj, "asset_id")
    }

    pub fn one_code(obj: &Bound<'_, PyAny>) -> PyResult<String> {
        one(obj, "code")
    }

    pub fn one_file_name(obj: &Bound<'_, PyAny>) -> PyResult<String> {
        one(obj, "file_name")
    }

    pub fn one_focus(obj: &Bound<'_, PyAny>) -> PyResult<String> {
        one(obj, "focus")
    }

    pub fn one_game_name(obj: &Bound<'_, PyAny>) -> PyResult<String> {
        one(obj, "game_name")
    }

    pub fn one_name(obj: &Bound<'_, PyAny>) -> PyResult<String> {
        one(obj, "name")
    }

    pub fn one_out_name(obj: &Bound<'_, PyAny>) -> PyResult<String> {
        one(obj, "out_name")
    }

    pub fn one_physics(obj: &Bound<'_, PyAny>) -> PyResult<String> {
        one(obj, "physics")
    }

    pub fn one_prompt(obj: &Bound<'_, PyAny>) -> PyResult<String> {
        one(obj, "prompt")
    }

    pub fn one_reference(obj: &Bound<'_, PyAny>) -> PyResult<String> {
        one(obj, "reference")
    }

    pub fn one_scene_name(obj: &Bound<'_, PyAny>) -> PyResult<String> {
        one(obj, "scene_name")
    }

    pub fn one_shot_file(obj: &Bound<'_, PyAny>) -> PyResult<String> {
        one(obj, "shot_file")
    }

    pub fn optional_dest_dir(obj: &Bound<'_, PyAny>) -> PyResult<Option<String>> {
        optional(obj, "dest_dir")
    }
}

fn get_engine_binary_inner() -> Result<Option<std::path::PathBuf>, String> {
    let out = port::get_engine_binary()?;
    Ok(out)
}

/// `get_engine_binary`.
#[pyfunction]
#[pyo3(name = "get_engine_binary", signature = ())]
fn get_engine_binary_py(py: Python<'_>) -> PyResult<Py<PyAny>> {
    get_engine_binary_inner()
        .map_err(crate::error)
        .and_then(|v| crate::pyconv::ToPy::into_py(v, py))
}

fn engine_status_inner() -> Result<serde_json::Value, String> {
    let out = port::engine_status()?;
    Ok(out)
}

/// `engine_status`.
#[pyfunction]
#[pyo3(name = "engine_status", signature = ())]
fn engine_status_py(py: Python<'_>) -> PyResult<Py<PyAny>> {
    engine_status_inner()
        .map_err(crate::error)
        .and_then(|v| crate::pyconv::ToPy::into_py(v, py))
}

fn list_scenes_inner() -> Result<Vec<String>, String> {
    let out = port::list_scenes()?;
    Ok(out)
}

/// `list_scenes`.
#[pyfunction]
#[pyo3(name = "list_scenes", signature = ())]
fn list_scenes_py() -> PyResult<Vec<String>> {
    list_scenes_inner().map_err(crate::error)
}

fn load_scene_inner(name: String) -> Result<serde_json::Value, String> {
    let out = port::load_scene(name)?;
    Ok(out)
}

/// `load_scene`.
#[pyfunction]
#[pyo3(name = "load_scene", signature = (name))]
fn load_scene_py(
    py: Python<'_>,
    #[pyo3(from_py_with = crate::py_str::one_name)] name: String,
) -> PyResult<Py<PyAny>> {
    load_scene_inner(name)
        .map_err(crate::error)
        .and_then(|v| crate::pyconv::ToPy::into_py(v, py))
}

fn save_scene_inner(name: String, data: Bound<'_, PyAny>) -> Result<serde_json::Value, String> {
    let data: serde_json::Value = crate::pyconv::FromPy::from_py(&data)?;
    let out = port::save_scene(name, data)?;
    Ok(out)
}

/// `save_scene`.
#[pyfunction]
#[pyo3(name = "save_scene", signature = (name, data))]
fn save_scene_py(
    py: Python<'_>,
    #[pyo3(from_py_with = crate::py_str::one_name)] name: String,
    data: Bound<'_, PyAny>,
) -> PyResult<Py<PyAny>> {
    save_scene_inner(name, data)
        .map_err(crate::error)
        .and_then(|v| crate::pyconv::ToPy::into_py(v, py))
}

fn add_asset_to_scene_inner(
    scene_name: String,
    asset_id: String,
    position: Option<Bound<'_, PyAny>>,
    physics: String,
    output_root: Option<Bound<'_, PyAny>>,
) -> Result<serde_json::Value, String> {
    let position: Option<Vec<f64>> = match &position {
        None => None,
        Some(v) => Some(crate::pyconv::FromPy::from_py(v)?),
    };
    let output_root: Option<std::path::PathBuf> = match &output_root {
        None => None,
        Some(v) => Some(crate::pyconv::FromPy::from_py(v)?),
    };
    let out = port::add_asset_to_scene(scene_name, asset_id, position, physics, output_root)?;
    Ok(out)
}

/// `add_asset_to_scene`.
#[pyfunction]
#[pyo3(name = "add_asset_to_scene", signature = (scene_name, asset_id, position=None, physics=String::from("dynamic"), output_root=None))]
fn add_asset_to_scene_py(
    py: Python<'_>,
    #[pyo3(from_py_with = crate::py_str::one_scene_name)] scene_name: String,
    #[pyo3(from_py_with = crate::py_str::one_asset_id)] asset_id: String,
    position: Option<Bound<'_, PyAny>>,
    #[pyo3(from_py_with = crate::py_str::one_physics)] physics: String,
    output_root: Option<Bound<'_, PyAny>>,
) -> PyResult<Py<PyAny>> {
    add_asset_to_scene_inner(scene_name, asset_id, position, physics, output_root)
        .map_err(crate::error)
        .and_then(|v| crate::pyconv::ToPy::into_py(v, py))
}

fn list_lua_scripts_inner() -> Result<Vec<String>, String> {
    let out = port::list_lua_scripts()?;
    Ok(out)
}

/// `list_lua_scripts`.
#[pyfunction]
#[pyo3(name = "list_lua_scripts", signature = ())]
fn list_lua_scripts_py() -> PyResult<Vec<String>> {
    list_lua_scripts_inner().map_err(crate::error)
}

fn read_lua_script_inner(name: String) -> Result<String, String> {
    let out = port::read_lua_script(name)?;
    Ok(out)
}

/// `read_lua_script`.
#[pyfunction]
#[pyo3(name = "read_lua_script", signature = (name))]
fn read_lua_script_py(
    #[pyo3(from_py_with = crate::py_str::one_name)] name: String,
) -> PyResult<String> {
    read_lua_script_inner(name).map_err(crate::error)
}

fn save_lua_script_inner(
    name: String,
    code: String,
    only_if_valid: bool,
) -> Result<serde_json::Value, String> {
    let out = port::save_lua_script(name, code, only_if_valid)?;
    Ok(out)
}

/// `save_lua_script`.
#[pyfunction]
#[pyo3(name = "save_lua_script", signature = (name, code, only_if_valid=false))]
fn save_lua_script_py(
    py: Python<'_>,
    #[pyo3(from_py_with = crate::py_str::one_name)] name: String,
    #[pyo3(from_py_with = crate::py_str::one_code)] code: String,
    only_if_valid: bool,
) -> PyResult<Py<PyAny>> {
    save_lua_script_inner(name, code, only_if_valid)
        .map_err(crate::error)
        .and_then(|v| crate::pyconv::ToPy::into_py(v, py))
}

fn edit_lua_script_inner(
    name: String,
    edits: Bound<'_, PyAny>,
) -> Result<serde_json::Value, String> {
    let edits: Vec<serde_json::Value> = crate::pyconv::FromPy::from_py(&edits)?;
    let out = port::edit_lua_script(name, edits)?;
    Ok(out)
}

/// `edit_lua_script`.
#[pyfunction]
#[pyo3(name = "edit_lua_script", signature = (name, edits))]
fn edit_lua_script_py(
    py: Python<'_>,
    #[pyo3(from_py_with = crate::py_str::one_name)] name: String,
    edits: Bound<'_, PyAny>,
) -> PyResult<Py<PyAny>> {
    edit_lua_script_inner(name, edits)
        .map_err(crate::error)
        .and_then(|v| crate::pyconv::ToPy::into_py(v, py))
}

fn validate_lua_code_inner(code: String) -> Result<serde_json::Value, String> {
    let out = port::validate_lua_code(code)?;
    Ok(out)
}

/// `validate_lua_code`.
#[pyfunction]
#[pyo3(name = "validate_lua_code", signature = (code))]
fn validate_lua_code_py(
    py: Python<'_>,
    #[pyo3(from_py_with = crate::py_str::one_code)] code: String,
) -> PyResult<Py<PyAny>> {
    validate_lua_code_inner(code)
        .map_err(crate::error)
        .and_then(|v| crate::pyconv::ToPy::into_py(v, py))
}

fn list_wgsl_shaders_inner() -> Result<Vec<String>, String> {
    let out = port::list_wgsl_shaders()?;
    Ok(out)
}

/// `list_wgsl_shaders`.
#[pyfunction]
#[pyo3(name = "list_wgsl_shaders", signature = ())]
fn list_wgsl_shaders_py() -> PyResult<Vec<String>> {
    list_wgsl_shaders_inner().map_err(crate::error)
}

fn read_wgsl_shader_inner(name: String) -> Result<String, String> {
    let out = port::read_wgsl_shader(name)?;
    Ok(out)
}

/// `read_wgsl_shader`.
#[pyfunction]
#[pyo3(name = "read_wgsl_shader", signature = (name))]
fn read_wgsl_shader_py(
    #[pyo3(from_py_with = crate::py_str::one_name)] name: String,
) -> PyResult<String> {
    read_wgsl_shader_inner(name).map_err(crate::error)
}

fn save_wgsl_shader_inner(name: String, code: String) -> Result<serde_json::Value, String> {
    let out = port::save_wgsl_shader(name, code)?;
    Ok(out)
}

/// `save_wgsl_shader`.
#[pyfunction]
#[pyo3(name = "save_wgsl_shader", signature = (name, code))]
fn save_wgsl_shader_py(
    py: Python<'_>,
    #[pyo3(from_py_with = crate::py_str::one_name)] name: String,
    #[pyo3(from_py_with = crate::py_str::one_code)] code: String,
) -> PyResult<Py<PyAny>> {
    save_wgsl_shader_inner(name, code)
        .map_err(crate::error)
        .and_then(|v| crate::pyconv::ToPy::into_py(v, py))
}

fn validate_wgsl_code_inner(code: String) -> Result<serde_json::Value, String> {
    let out = port::validate_wgsl_code(code)?;
    Ok(out)
}

/// `validate_wgsl_code`.
#[pyfunction]
#[pyo3(name = "validate_wgsl_code", signature = (code))]
fn validate_wgsl_code_py(
    py: Python<'_>,
    #[pyo3(from_py_with = crate::py_str::one_code)] code: String,
) -> PyResult<Py<PyAny>> {
    validate_wgsl_code_inner(code)
        .map_err(crate::error)
        .and_then(|v| crate::pyconv::ToPy::into_py(v, py))
}

fn ai_generate_lua_inner(prompt: String) -> Result<String, String> {
    let out = port::ai_generate_lua(prompt)?;
    Ok(out)
}

/// `ai_generate_lua`.
#[pyfunction]
#[pyo3(name = "ai_generate_lua", signature = (prompt))]
fn ai_generate_lua_py(
    #[pyo3(from_py_with = crate::py_str::one_prompt)] prompt: String,
) -> PyResult<String> {
    ai_generate_lua_inner(prompt).map_err(crate::error)
}

fn ai_generate_wgsl_inner(prompt: String) -> Result<String, String> {
    let out = port::ai_generate_wgsl(prompt)?;
    Ok(out)
}

/// `ai_generate_wgsl`.
#[pyfunction]
#[pyo3(name = "ai_generate_wgsl", signature = (prompt))]
fn ai_generate_wgsl_py(
    #[pyo3(from_py_with = crate::py_str::one_prompt)] prompt: String,
) -> PyResult<String> {
    ai_generate_wgsl_inner(prompt).map_err(crate::error)
}

fn run_headless_check_inner(scene_name: String) -> Result<serde_json::Value, String> {
    let out = port::run_headless_check(scene_name)?;
    Ok(out)
}

/// `run_headless_check`.
#[pyfunction]
#[pyo3(name = "run_headless_check", signature = (scene_name=String::from("default_scene.json")))]
fn run_headless_check_py(
    py: Python<'_>,
    #[pyo3(from_py_with = crate::py_str::one_scene_name)] scene_name: String,
) -> PyResult<Py<PyAny>> {
    run_headless_check_inner(scene_name)
        .map_err(crate::error)
        .and_then(|v| crate::pyconv::ToPy::into_py(v, py))
}

fn guess_main_scene_inner() -> Result<Option<String>, String> {
    let out = port::guess_main_scene()?;
    Ok(out)
}

/// `guess_main_scene`.
#[pyfunction]
#[pyo3(name = "guess_main_scene", signature = ())]
fn guess_main_scene_py() -> PyResult<Option<String>> {
    guess_main_scene_inner().map_err(crate::error)
}

fn run_lua_smoke_inner(
    scene_name: String,
    frames: i64,
    presses: Option<Bound<'_, PyAny>>,
    clicks: Option<Bound<'_, PyAny>>,
    mouse: Option<Bound<'_, PyAny>>,
) -> Result<serde_json::Value, String> {
    let presses: Option<Vec<String>> = match &presses {
        None => None,
        Some(v) => Some(
            crate::pyconv::FromPy::from_py(v).map_err(|e| crate::pyconv::argument("presses", e))?,
        ),
    };
    let clicks: Option<Vec<String>> = match &clicks {
        None => None,
        Some(v) => Some(
            crate::pyconv::FromPy::from_py(v).map_err(|e| crate::pyconv::argument("clicks", e))?,
        ),
    };
    let mouse: Option<Vec<String>> = match &mouse {
        None => None,
        Some(v) => Some(
            crate::pyconv::FromPy::from_py(v).map_err(|e| crate::pyconv::argument("mouse", e))?,
        ),
    };
    let out = port::run_lua_smoke(scene_name, frames, presses, clicks, mouse)?;
    Ok(out)
}

/// `run_lua_smoke`.
#[pyfunction]
#[pyo3(name = "run_lua_smoke", signature = (scene_name=String::from("default_scene.json"), frames=120, presses=None, clicks=None, mouse=None))]
fn run_lua_smoke_py(
    py: Python<'_>,
    #[pyo3(from_py_with = crate::py_str::one_scene_name)] scene_name: String,
    frames: i64,
    presses: Option<Bound<'_, PyAny>>,
    clicks: Option<Bound<'_, PyAny>>,
    mouse: Option<Bound<'_, PyAny>>,
) -> PyResult<Py<PyAny>> {
    run_lua_smoke_inner(scene_name, frames, presses, clicks, mouse)
        .map_err(crate::error)
        .and_then(|v| crate::pyconv::ToPy::into_py(v, py))
}

fn screenshot_scene_inner(
    scene_name: String,
    out_name: String,
    shot_time: f64,
    presses: Option<Bound<'_, PyAny>>,
    clicks: Option<Bound<'_, PyAny>>,
) -> Result<serde_json::Value, String> {
    let presses: Option<Vec<String>> = match &presses {
        None => None,
        Some(v) => Some(
            crate::pyconv::FromPy::from_py(v).map_err(|e| crate::pyconv::argument("presses", e))?,
        ),
    };
    let clicks: Option<Vec<String>> = match &clicks {
        None => None,
        Some(v) => Some(
            crate::pyconv::FromPy::from_py(v).map_err(|e| crate::pyconv::argument("clicks", e))?,
        ),
    };
    let out = port::screenshot_scene(scene_name, out_name, shot_time, presses, clicks)?;
    Ok(out)
}

/// `screenshot_scene`.
#[pyfunction]
#[pyo3(name = "screenshot_scene", signature = (scene_name=String::from("default_scene.json"), out_name=String::from(""), shot_time=3.0, presses=None, clicks=None))]
fn screenshot_scene_py(
    py: Python<'_>,
    #[pyo3(from_py_with = crate::py_str::one_scene_name)] scene_name: String,
    #[pyo3(from_py_with = crate::py_str::one_out_name)] out_name: String,
    shot_time: f64,
    presses: Option<Bound<'_, PyAny>>,
    clicks: Option<Bound<'_, PyAny>>,
) -> PyResult<Py<PyAny>> {
    screenshot_scene_inner(scene_name, out_name, shot_time, presses, clicks)
        .map_err(crate::error)
        .and_then(|v| crate::pyconv::ToPy::into_py(v, py))
}

fn critique_screenshot_inner(
    shot_file: String,
    reference: String,
    focus: String,
) -> Result<serde_json::Value, String> {
    let out = port::critique_screenshot(shot_file, reference, focus)?;
    Ok(out)
}

/// `critique_screenshot`.
#[pyfunction]
#[pyo3(name = "critique_screenshot", signature = (shot_file, reference=String::from(""), focus=String::from("")))]
fn critique_screenshot_py(
    py: Python<'_>,
    #[pyo3(from_py_with = crate::py_str::one_shot_file)] shot_file: String,
    #[pyo3(from_py_with = crate::py_str::one_reference)] reference: String,
    #[pyo3(from_py_with = crate::py_str::one_focus)] focus: String,
) -> PyResult<Py<PyAny>> {
    critique_screenshot_inner(shot_file, reference, focus)
        .map_err(crate::error)
        .and_then(|v| crate::pyconv::ToPy::into_py(v, py))
}

fn get_updater_prefs_inner() -> Result<serde_json::Value, String> {
    let out = port::get_updater_prefs()?;
    Ok(out)
}

/// `get_updater_prefs`.
#[pyfunction]
#[pyo3(name = "get_updater_prefs", signature = ())]
fn get_updater_prefs_py(py: Python<'_>) -> PyResult<Py<PyAny>> {
    get_updater_prefs_inner()
        .map_err(crate::error)
        .and_then(|v| crate::pyconv::ToPy::into_py(v, py))
}

fn save_updater_prefs_inner(
    auto_check: Option<bool>,
    auto_rebuild: Option<bool>,
) -> Result<serde_json::Value, String> {
    let out = port::save_updater_prefs(auto_check, auto_rebuild)?;
    Ok(out)
}

/// `save_updater_prefs`.
#[pyfunction]
#[pyo3(name = "save_updater_prefs", signature = (auto_check=None, auto_rebuild=None))]
fn save_updater_prefs_py(
    py: Python<'_>,
    auto_check: Option<bool>,
    auto_rebuild: Option<bool>,
) -> PyResult<Py<PyAny>> {
    save_updater_prefs_inner(auto_check, auto_rebuild)
        .map_err(crate::error)
        .and_then(|v| crate::pyconv::ToPy::into_py(v, py))
}

fn parse_locked_versions_inner(
    lock_path: Option<Bound<'_, PyAny>>,
) -> Result<serde_json::Value, String> {
    let lock_path: Option<std::path::PathBuf> = match &lock_path {
        None => None,
        Some(v) => Some(crate::pyconv::FromPy::from_py(v)?),
    };
    let out = port::parse_locked_versions(lock_path)?;
    Ok(out)
}

/// `parse_locked_versions`.
#[pyfunction]
#[pyo3(name = "parse_locked_versions", signature = (lock_path=None))]
fn parse_locked_versions_py(
    py: Python<'_>,
    lock_path: Option<Bound<'_, PyAny>>,
) -> PyResult<Py<PyAny>> {
    parse_locked_versions_inner(lock_path)
        .map_err(crate::error)
        .and_then(|v| crate::pyconv::ToPy::into_py(v, py))
}

fn check_engine_updates_inner(online: bool) -> Result<serde_json::Value, String> {
    let out = port::check_engine_updates(online)?;
    Ok(out)
}

/// `check_engine_updates`.
#[pyfunction]
#[pyo3(name = "check_engine_updates", signature = (online=true))]
fn check_engine_updates_py(py: Python<'_>, online: bool) -> PyResult<Py<PyAny>> {
    check_engine_updates_inner(online)
        .map_err(crate::error)
        .and_then(|v| crate::pyconv::ToPy::into_py(v, py))
}

fn get_update_status_inner() -> Result<serde_json::Value, String> {
    let out = port::get_update_status()?;
    Ok(out)
}

/// `get_update_status`.
#[pyfunction]
#[pyo3(name = "get_update_status", signature = ())]
fn get_update_status_py(py: Python<'_>) -> PyResult<Py<PyAny>> {
    get_update_status_inner()
        .map_err(crate::error)
        .and_then(|v| crate::pyconv::ToPy::into_py(v, py))
}

fn trigger_engine_update_inner(rebuild: bool) -> Result<serde_json::Value, String> {
    let out = port::trigger_engine_update(rebuild)?;
    Ok(out)
}

/// `trigger_engine_update`.
#[pyfunction]
#[pyo3(name = "trigger_engine_update", signature = (rebuild=true))]
fn trigger_engine_update_py(py: Python<'_>, rebuild: bool) -> PyResult<Py<PyAny>> {
    trigger_engine_update_inner(rebuild)
        .map_err(crate::error)
        .and_then(|v| crate::pyconv::ToPy::into_py(v, py))
}

fn list_prefabs_inner() -> Result<Vec<serde_json::Value>, String> {
    let out = port::list_prefabs()?;
    Ok(out)
}

/// `list_prefabs`.
#[pyfunction]
#[pyo3(name = "list_prefabs", signature = ())]
fn list_prefabs_py(py: Python<'_>) -> PyResult<Py<PyAny>> {
    list_prefabs_inner()
        .map_err(crate::error)
        .and_then(|v| crate::pyconv::ToPy::into_py(v, py))
}

fn save_prefab_inner(
    name: String,
    entities: Bound<'_, PyAny>,
) -> Result<serde_json::Value, String> {
    let entities: Vec<serde_json::Value> = crate::pyconv::FromPy::from_py(&entities)?;
    let out = port::save_prefab(name, entities)?;
    Ok(out)
}

/// `save_prefab`.
#[pyfunction]
#[pyo3(name = "save_prefab", signature = (name, entities))]
fn save_prefab_py(
    py: Python<'_>,
    #[pyo3(from_py_with = crate::py_str::one_name)] name: String,
    entities: Bound<'_, PyAny>,
) -> PyResult<Py<PyAny>> {
    save_prefab_inner(name, entities)
        .map_err(crate::error)
        .and_then(|v| crate::pyconv::ToPy::into_py(v, py))
}

fn load_prefab_inner(file_name: String) -> Result<serde_json::Value, String> {
    let out = port::load_prefab(file_name)?;
    Ok(out)
}

/// `load_prefab`.
#[pyfunction]
#[pyo3(name = "load_prefab", signature = (file_name))]
fn load_prefab_py(
    py: Python<'_>,
    #[pyo3(from_py_with = crate::py_str::one_file_name)] file_name: String,
) -> PyResult<Py<PyAny>> {
    load_prefab_inner(file_name)
        .map_err(crate::error)
        .and_then(|v| crate::pyconv::ToPy::into_py(v, py))
}

fn list_spawnable_3d_assets_inner(
    output_root: Option<Bound<'_, PyAny>>,
    limit: i64,
) -> Result<Vec<serde_json::Value>, String> {
    let output_root: Option<std::path::PathBuf> = match &output_root {
        None => None,
        Some(v) => Some(crate::pyconv::FromPy::from_py(v)?),
    };
    let out = port::list_spawnable_3d_assets(output_root, limit)?;
    Ok(out)
}

/// `list_spawnable_3d_assets`.
#[pyfunction]
#[pyo3(name = "list_spawnable_3d_assets", signature = (output_root=None, limit=80))]
fn list_spawnable_3d_assets_py(
    py: Python<'_>,
    output_root: Option<Bound<'_, PyAny>>,
    limit: i64,
) -> PyResult<Py<PyAny>> {
    list_spawnable_3d_assets_inner(output_root, limit)
        .map_err(crate::error)
        .and_then(|v| crate::pyconv::ToPy::into_py(v, py))
}

fn export_standalone_game_inner(
    scene_name: String,
    game_name: String,
    dest_dir: Option<String>,
) -> Result<serde_json::Value, String> {
    let out = port::export_standalone_game(scene_name, game_name, dest_dir)?;
    Ok(out)
}

/// `export_standalone_game`.
#[pyfunction]
#[pyo3(name = "export_standalone_game", signature = (scene_name=String::from("default_scene.json"), game_name=String::from(""), dest_dir=None))]
fn export_standalone_game_py(
    py: Python<'_>,
    #[pyo3(from_py_with = crate::py_str::one_scene_name)] scene_name: String,
    #[pyo3(from_py_with = crate::py_str::one_game_name)] game_name: String,
    #[pyo3(from_py_with = crate::py_str::optional_dest_dir)] dest_dir: Option<String>,
) -> PyResult<Py<PyAny>> {
    export_standalone_game_inner(scene_name, game_name, dest_dir)
        .map_err(crate::error)
        .and_then(|v| crate::pyconv::ToPy::into_py(v, py))
}

fn export_web_game_inner(
    scene_name: String,
    game_name: String,
    dest_dir: Option<String>,
) -> Result<serde_json::Value, String> {
    let out = port::export_web_game(scene_name, game_name, dest_dir)?;
    Ok(out)
}

/// `export_web_game`.
#[pyfunction]
#[pyo3(name = "export_web_game", signature = (scene_name=String::from("default_scene.json"), game_name=String::from(""), dest_dir=None))]
fn export_web_game_py(
    py: Python<'_>,
    #[pyo3(from_py_with = crate::py_str::one_scene_name)] scene_name: String,
    #[pyo3(from_py_with = crate::py_str::one_game_name)] game_name: String,
    #[pyo3(from_py_with = crate::py_str::optional_dest_dir)] dest_dir: Option<String>,
) -> PyResult<Py<PyAny>> {
    export_web_game_inner(scene_name, game_name, dest_dir)
        .map_err(crate::error)
        .and_then(|v| crate::pyconv::ToPy::into_py(v, py))
}

#[cfg(feature = "python-module")]
#[pymodule]
#[pyo3(name = "_native")]
fn native_module(m: &Bound<'_, PyModule>) -> PyResult<()> {
    let _ = crate::NATIVE.set(m.py(), m.clone().unbind());
    m.add_function(wrap_pyfunction!(crate::unpickled_error, m)?)?;
    m.add_function(wrap_pyfunction!(crate::get_engine_binary_py, m)?)?;
    m.add_function(wrap_pyfunction!(crate::engine_status_py, m)?)?;
    m.add_function(wrap_pyfunction!(crate::list_scenes_py, m)?)?;
    m.add_function(wrap_pyfunction!(crate::load_scene_py, m)?)?;
    m.add_function(wrap_pyfunction!(crate::save_scene_py, m)?)?;
    m.add_function(wrap_pyfunction!(crate::add_asset_to_scene_py, m)?)?;
    m.add_function(wrap_pyfunction!(crate::list_lua_scripts_py, m)?)?;
    m.add_function(wrap_pyfunction!(crate::read_lua_script_py, m)?)?;
    m.add_function(wrap_pyfunction!(crate::save_lua_script_py, m)?)?;
    m.add_function(wrap_pyfunction!(crate::edit_lua_script_py, m)?)?;
    m.add_function(wrap_pyfunction!(crate::validate_lua_code_py, m)?)?;
    m.add_function(wrap_pyfunction!(crate::list_wgsl_shaders_py, m)?)?;
    m.add_function(wrap_pyfunction!(crate::read_wgsl_shader_py, m)?)?;
    m.add_function(wrap_pyfunction!(crate::save_wgsl_shader_py, m)?)?;
    m.add_function(wrap_pyfunction!(crate::validate_wgsl_code_py, m)?)?;
    m.add_function(wrap_pyfunction!(crate::ai_generate_lua_py, m)?)?;
    m.add_function(wrap_pyfunction!(crate::ai_generate_wgsl_py, m)?)?;
    m.add_function(wrap_pyfunction!(crate::run_headless_check_py, m)?)?;
    m.add_function(wrap_pyfunction!(crate::guess_main_scene_py, m)?)?;
    m.add_function(wrap_pyfunction!(crate::run_lua_smoke_py, m)?)?;
    m.add_function(wrap_pyfunction!(crate::screenshot_scene_py, m)?)?;
    m.add_function(wrap_pyfunction!(crate::critique_screenshot_py, m)?)?;
    m.add_function(wrap_pyfunction!(crate::get_updater_prefs_py, m)?)?;
    m.add_function(wrap_pyfunction!(crate::save_updater_prefs_py, m)?)?;
    m.add_function(wrap_pyfunction!(crate::parse_locked_versions_py, m)?)?;
    m.add_function(wrap_pyfunction!(crate::check_engine_updates_py, m)?)?;
    m.add_function(wrap_pyfunction!(crate::get_update_status_py, m)?)?;
    m.add_function(wrap_pyfunction!(crate::trigger_engine_update_py, m)?)?;
    m.add_function(wrap_pyfunction!(crate::list_prefabs_py, m)?)?;
    m.add_function(wrap_pyfunction!(crate::save_prefab_py, m)?)?;
    m.add_function(wrap_pyfunction!(crate::load_prefab_py, m)?)?;
    m.add_function(wrap_pyfunction!(crate::list_spawnable_3d_assets_py, m)?)?;
    m.add_function(wrap_pyfunction!(crate::export_standalone_game_py, m)?)?;
    m.add_function(wrap_pyfunction!(crate::export_web_game_py, m)?)?;
    Ok(())
}
