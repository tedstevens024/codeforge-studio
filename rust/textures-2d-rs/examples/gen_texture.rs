//! `gen_texture <spec.json> <out_dir>`: runs the port once, for rust/port_tools/check_textures.py.
fn main() {
    let a: Vec<String> = std::env::args().collect();
    let spec: serde_json::Value =
        serde_json::from_str(&std::fs::read_to_string(&a[1]).unwrap()).unwrap();
    match textures_2d_rs::port::generate_texture_pbr(spec, a[2].clone().into()) {
        Ok(v) => println!("{v}"),
        Err(e) => println!("ERR {e}"),
    }
}
