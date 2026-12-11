"""Hand patch for a crate's generated src/pyconv.rs (redo after every `rust-anything refresh`): numpy arrays cross
the Python binding as the recorder writes them, {"$numpy": {dtype, shape, values}}, both ways.
Usage: python rust/port_tools/patch_pyconv_numpy.py rust/<crate>"""
import sys
from pathlib import Path
p = Path(sys.argv[1]) / "src" / "pyconv.rs"; s = p.read_text(encoding="utf-8")
if "$numpy" in s: print("already patched"); sys.exit(0)
anchor = "    // An instance that keeps its fields in `__dict__`"
assert anchor in s
s = s.replace(anchor, '''    // HAND PATCH (port_tools/patch_pyconv_numpy.py): a numpy array as the recorder writes it.
    if obj.get_type().name().map(|n| n == "ndarray").unwrap_or(false) {
        let dtype = obj.getattr("dtype").and_then(|d| d.str()).map_err(|e| e.to_string())?.to_string();
        let shape = from_py(&obj.getattr("shape").map_err(|e| e.to_string())?)?;
        let shape = shape.get("$tuple").cloned().unwrap_or(shape);
        let values = from_py(&obj.call_method0("tolist").map_err(|e| e.to_string())?)?;
        return Ok(json!({"$numpy": {"dtype": dtype, "shape": shape, "values": values}}));
    }
''' + anchor, 1)
old = '''        "$set" => PySet::new(py, list(items())?)?.into_any().unbind(),'''
assert old in s
s = s.replace(old, old + '''
        // HAND PATCH (port_tools/patch_pyconv_numpy.py): `{"$numpy": {dtype, shape, values}}` back to an ndarray.
        "$numpy" => {
            let values = to_py(py, inner.get("values").unwrap_or(&Value::Null))?;
            let dtype = inner.get("dtype").and_then(Value::as_str).unwrap_or("float64");
            let shape = to_py(py, inner.get("shape").unwrap_or(&Value::Null))?;
            let np = py.import("numpy")?;
            np.getattr("array")?
                .call1((values, dtype))?
                .call_method1("reshape", (shape,))?
                .unbind()
        }''', 1)
p.write_text(s, encoding="utf-8", newline="\n"); print("patched", p)
