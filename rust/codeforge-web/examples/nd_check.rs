//! Prints values for rust/port_tools/check_nd.py to compare with numpy/scipy.
use codeforge_web::nd::*;
use codeforge_web::np_random::Generator;
use codeforge_web::pyjson::float_repr;
fn main() {
    let a: Vec<String> = std::env::args().collect();
    let mut g = Generator::default_rng(a[1].parse().unwrap());
    let xs = rng_random(&mut g, &[4000], DType::F32);
    let s = (&xs * 80.0) - 40.0;
    let e = (&xs * -30.0) + 5.0;
    let out: Vec<String> = s
        .sin()
        .d
        .iter()
        .chain(s.cos().d.iter())
        .chain(e.exp().d.iter())
        .map(|v| float_repr(*v))
        .collect();
    println!("{}", out.join(" "));
    let img = rng_random(&mut g, &[37, 41], DType::F32);
    for (sig, m) in [
        (4.0, Mode::Wrap),
        (0.7, Mode::Wrap),
        (1.2, Mode::Reflect),
        (2.5, Mode::Nearest),
        (1.0, Mode::Mirror),
        (1.5, Mode::Constant),
    ] {
        let f = gaussian_filter(&img, sig, m);
        println!(
            "{}",
            f.d.iter()
                .map(|v| float_repr(*v))
                .collect::<Vec<_>>()
                .join(" ")
        );
        let f64img = img.astype(DType::F64);
        let f = gaussian_filter(&f64img, sig, m);
        println!(
            "{}",
            f.d.iter()
                .map(|v| float_repr(*v))
                .collect::<Vec<_>>()
                .join(" ")
        );
    }
    let p = xs.powf(0.45);
    println!(
        "{}",
        p.d.iter()
            .map(|v| float_repr(*v))
            .collect::<Vec<_>>()
            .join(" ")
    );
    println!("{}", float_repr(xs.sum()));
    println!("{}", float_repr(xs.astype(DType::F64).sum()));
}
