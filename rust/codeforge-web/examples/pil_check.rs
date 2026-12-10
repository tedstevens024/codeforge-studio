//! Prints resize/convert results for check_pil.py: `pil_check <in.png> <w> <h> <filter> <mode> <out.png>`.
use codeforge_web::pil::{Filter, Img, Mode};
use std::path::Path;
fn main() {
    let a: Vec<String> = std::env::args().collect();
    let im = Img::open_png(Path::new(&a[1])).unwrap();
    let mode = match a[5].as_str() {
        "L" => Mode::L,
        "LA" => Mode::LA,
        "RGB" => Mode::RGB,
        _ => Mode::RGBA,
    };
    let f = Filter::from_pil(a[4].parse().unwrap()).unwrap();
    let out = im
        .convert(mode)
        .resize(a[2].parse().unwrap(), a[3].parse().unwrap(), f);
    out.save_png(Path::new(&a[6])).unwrap();
}
