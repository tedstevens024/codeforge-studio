//! Python bindings for `generators/humanoid_anims.py`: generated from the signatures in `port.rs` by rust-anything.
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

    pub fn one_text(obj: &Bound<'_, PyAny>) -> PyResult<String> {
        one(obj, "text")
    }
}

fn is_humanoid_rig_inner(names: Bound<'_, PyAny>) -> Result<bool, String> {
    let names: serde_json::Value = crate::pyconv::FromPy::from_py(&names)?;
    let out = port::is_humanoid_rig(names)?;
    Ok(out)
}

/// `is_humanoid_rig`.
#[pyfunction]
#[pyo3(name = "is_humanoid_rig", signature = (names))]
fn is_humanoid_rig_py(names: Bound<'_, PyAny>) -> PyResult<bool> {
    is_humanoid_rig_inner(names).map_err(crate::error)
}

fn match_humanoid_clip_inner(text: String) -> Result<Option<String>, String> {
    let out = port::match_humanoid_clip(text)?;
    Ok(out)
}

/// `match_humanoid_clip`.
#[pyfunction]
#[pyo3(name = "match_humanoid_clip", signature = (text))]
fn match_humanoid_clip_py(
    #[pyo3(from_py_with = crate::py_str::one_text)] text: String,
) -> PyResult<Option<String>> {
    match_humanoid_clip_inner(text).map_err(crate::error)
}

fn finger_curl_rotations_inner(
    bones: Bound<'_, PyAny>,
    side: Bound<'_, PyAny>,
    curl: Bound<'_, PyAny>,
    thumb: Option<Bound<'_, PyAny>>,
) -> Result<serde_json::Value, String> {
    let bones: serde_json::Value = crate::pyconv::FromPy::from_py(&bones)?;
    let side: serde_json::Value = crate::pyconv::FromPy::from_py(&side)?;
    let curl: serde_json::Value = crate::pyconv::FromPy::from_py(&curl)?;
    let thumb: Option<serde_json::Value> = match &thumb {
        None => None,
        Some(v) => Some(crate::pyconv::FromPy::from_py(v)?),
    };
    let out = port::finger_curl_rotations(bones, side, curl, thumb)?;
    Ok(out)
}

/// `finger_curl_rotations`.
#[pyfunction]
#[pyo3(name = "finger_curl_rotations", signature = (bones, side, curl, thumb=None))]
fn finger_curl_rotations_py(
    py: Python<'_>,
    bones: Bound<'_, PyAny>,
    side: Bound<'_, PyAny>,
    curl: Bound<'_, PyAny>,
    thumb: Option<Bound<'_, PyAny>>,
) -> PyResult<Py<PyAny>> {
    finger_curl_rotations_inner(bones, side, curl, thumb)
        .map_err(crate::error)
        .and_then(|v| crate::pyconv::ToPy::into_py(v, py))
}

fn arm_pose_euler_inner(
    bones: Bound<'_, PyAny>,
    side: Bound<'_, PyAny>,
    pitch: Bound<'_, PyAny>,
    out: Bound<'_, PyAny>,
    bend: Bound<'_, PyAny>,
    out2: Option<Bound<'_, PyAny>>,
) -> Result<serde_json::Value, String> {
    let bones: serde_json::Value = crate::pyconv::FromPy::from_py(&bones)?;
    let side: serde_json::Value = crate::pyconv::FromPy::from_py(&side)?;
    let pitch: serde_json::Value = crate::pyconv::FromPy::from_py(&pitch)?;
    let out: serde_json::Value = crate::pyconv::FromPy::from_py(&out)?;
    let bend: serde_json::Value = crate::pyconv::FromPy::from_py(&bend)?;
    let out2: Option<serde_json::Value> = match &out2 {
        None => None,
        Some(v) => Some(crate::pyconv::FromPy::from_py(v)?),
    };
    let out = port::arm_pose_euler(bones, side, pitch, out, bend, out2)?;
    Ok(out)
}

/// `arm_pose_euler`.
#[pyfunction]
#[pyo3(name = "arm_pose_euler", signature = (bones, side, pitch, out, bend, out2=None))]
fn arm_pose_euler_py(
    py: Python<'_>,
    bones: Bound<'_, PyAny>,
    side: Bound<'_, PyAny>,
    pitch: Bound<'_, PyAny>,
    out: Bound<'_, PyAny>,
    bend: Bound<'_, PyAny>,
    out2: Option<Bound<'_, PyAny>>,
) -> PyResult<Py<PyAny>> {
    arm_pose_euler_inner(bones, side, pitch, out, bend, out2)
        .map_err(crate::error)
        .and_then(|v| crate::pyconv::ToPy::into_py(v, py))
}

fn build_humanoid_clip_inner(
    clip_id: Bound<'_, PyAny>,
    bones: Bound<'_, PyAny>,
    dimension: Option<Bound<'_, PyAny>>,
    duration: Option<Bound<'_, PyAny>>,
) -> Result<serde_json::Value, String> {
    let clip_id: serde_json::Value = crate::pyconv::FromPy::from_py(&clip_id)?;
    let bones: serde_json::Value = crate::pyconv::FromPy::from_py(&bones)?;
    let dimension: Option<serde_json::Value> = match &dimension {
        None => None,
        Some(v) => Some(crate::pyconv::FromPy::from_py(v)?),
    };
    let duration: Option<serde_json::Value> = match &duration {
        None => None,
        Some(v) => Some(crate::pyconv::FromPy::from_py(v)?),
    };
    let out = port::build_humanoid_clip(clip_id, bones, dimension, duration)?;
    Ok(out)
}

/// `build_humanoid_clip`.
#[pyfunction]
#[pyo3(name = "build_humanoid_clip", signature = (clip_id, bones, dimension=None, duration=None))]
fn build_humanoid_clip_py(
    py: Python<'_>,
    clip_id: Bound<'_, PyAny>,
    bones: Bound<'_, PyAny>,
    #[pyo3(from_py_with = crate::pyconv::given)] dimension: Option<Bound<'_, PyAny>>,
    #[pyo3(from_py_with = crate::pyconv::given)] duration: Option<Bound<'_, PyAny>>,
) -> PyResult<Py<PyAny>> {
    build_humanoid_clip_inner(clip_id, bones, dimension, duration)
        .map_err(crate::error)
        .and_then(|v| crate::pyconv::ToPy::into_py(v, py))
}

#[cfg(feature = "python-module")]
#[pymodule]
#[pyo3(name = "_native")]
fn native_module(m: &Bound<'_, PyModule>) -> PyResult<()> {
    let _ = crate::NATIVE.set(m.py(), m.clone().unbind());
    m.add_function(wrap_pyfunction!(crate::unpickled_error, m)?)?;
    m.add_function(wrap_pyfunction!(crate::is_humanoid_rig_py, m)?)?;
    m.add_function(wrap_pyfunction!(crate::match_humanoid_clip_py, m)?)?;
    m.add_function(wrap_pyfunction!(crate::finger_curl_rotations_py, m)?)?;
    m.add_function(wrap_pyfunction!(crate::arm_pose_euler_py, m)?)?;
    m.add_function(wrap_pyfunction!(crate::build_humanoid_clip_py, m)?)?;
    Ok(())
}
