//! Prints draws from codeforge_web::np_random for rust/port_tools/check_np_random.py to compare with numpy.
use codeforge_web::np_random::Generator;

fn main() {
    let seeds: [u128; 8] = [
        0,
        1,
        7,
        42,
        12345,
        4_294_967_295,
        4_294_967_296,
        340_282_366_920_938_463_463_374_607_431_768_211_455,
    ];
    for s in seeds {
        let mut g = Generator::default_rng(s);
        let mut out: Vec<String> = Vec::new();
        for _ in 0..5 {
            out.push(codeforge_web::pyjson::float_repr(g.random()));
        }
        for _ in 0..5 {
            out.push(codeforge_web::pyjson::float_repr(g.uniform(-0.25, 3.5)));
        }
        for (lo, hi) in [
            (0i64, 10i64),
            (-5, 5),
            (0, 1),
            (0, 1_000_000),
            (0, 6_000_000_000),
            (3, 4),
        ] {
            out.push(g.integers(lo, hi).to_string());
        }
        out.push(g.choice_index(7).to_string());
        out.push(g.choice_weighted(&[0.1, 0.6, 0.3]).to_string());
        let mut v: Vec<i32> = (0..10).collect();
        g.shuffle(&mut v);
        out.push(format!("{v:?}").replace(' ', ""));
        out.push(codeforge_web::pyjson::float_repr(g.random()));
        for _ in 0..400 {
            out.push(codeforge_web::pyjson::float_repr(g.standard_normal()));
        }
        for _ in 0..5 {
            out.push(codeforge_web::pyjson::float_repr(g.normal(2.5, 0.75)));
        }
        println!("{s} {}", out.join(" "));
    }
}
