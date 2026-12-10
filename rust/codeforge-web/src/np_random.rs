//! numpy's `np.random.default_rng(seed)`: SeedSequence + PCG64, with the Generator methods the generators use
//! (random, uniform, integers, choice, shuffle). Same seed, same numbers, bit for bit
//! (checked against numpy by `rust/port_tools/check_np_random.py`).

const INIT_A: u32 = 0x43b0_d7e5;
const MULT_A: u32 = 0x931e_8875;
const INIT_B: u32 = 0x8b51_f9dd;
const MULT_B: u32 = 0x58f3_8ded;
const MIX_MULT_L: u32 = 0xca01_f9dd;
const MIX_MULT_R: u32 = 0x4973_f715;
const XSHIFT: u32 = 16;
const POOL_SIZE: usize = 4;

fn hashmix(value: u32, hash_const: &mut u32) -> u32 {
    let mut v = value ^ *hash_const;
    *hash_const = hash_const.wrapping_mul(MULT_A);
    v = v.wrapping_mul(*hash_const);
    v ^ (v >> XSHIFT)
}

fn mix(x: u32, y: u32) -> u32 {
    let r = MIX_MULT_L
        .wrapping_mul(x)
        .wrapping_sub(MIX_MULT_R.wrapping_mul(y));
    r ^ (r >> XSHIFT)
}

/// `np.random.SeedSequence(entropy)` for a non-negative integer entropy.
pub struct SeedSequence {
    pool: [u32; POOL_SIZE],
}

impl SeedSequence {
    pub fn new(entropy: u128) -> Self {
        // _coerce_to_uint32_array: little-endian 32-bit words, at least one.
        let mut words = Vec::new();
        let mut e = entropy;
        loop {
            words.push((e & 0xffff_ffff) as u32);
            e >>= 32;
            if e == 0 {
                break;
            }
        }
        let mut pool = [0u32; POOL_SIZE];
        let mut hc = INIT_A;
        for (i, slot) in pool.iter_mut().enumerate() {
            *slot = hashmix(words.get(i).copied().unwrap_or(0), &mut hc);
        }
        for i_src in 0..POOL_SIZE {
            for i_dst in 0..POOL_SIZE {
                if i_src != i_dst {
                    let v = hashmix(pool[i_src], &mut hc);
                    pool[i_dst] = mix(pool[i_dst], v);
                }
            }
        }
        for &w in words.iter().skip(POOL_SIZE) {
            for slot in &mut pool {
                let v = hashmix(w, &mut hc);
                *slot = mix(*slot, v);
            }
        }
        Self { pool }
    }

    /// `generate_state(n_words, np.uint32)`.
    pub fn generate_state_u32(&self, n: usize) -> Vec<u32> {
        let mut hc = INIT_B;
        (0..n)
            .map(|i| {
                let mut v = self.pool[i % POOL_SIZE] ^ hc;
                hc = hc.wrapping_mul(MULT_B);
                v = v.wrapping_mul(hc);
                v ^ (v >> XSHIFT)
            })
            .collect()
    }

    /// `generate_state(n_words, np.uint64)`.
    pub fn generate_state_u64(&self, n: usize) -> Vec<u64> {
        self.generate_state_u32(n * 2)
            .chunks(2)
            .map(|c| u64::from(c[0]) | (u64::from(c[1]) << 32))
            .collect()
    }
}

const PCG_MULT: u128 = (2_549_297_995_355_413_924u128 << 64) | 4_865_540_595_714_422_341u128;

/// numpy's `Generator(PCG64(seed))`.
pub struct Generator {
    state: u128,
    inc: u128,
    has_u32: bool,
    u32_buf: u32,
}

impl Generator {
    /// `np.random.default_rng(seed)` for a non-negative integer seed.
    pub fn default_rng(seed: u128) -> Self {
        let v = SeedSequence::new(seed).generate_state_u64(4);
        let initstate = (u128::from(v[0]) << 64) | u128::from(v[1]);
        let initseq = (u128::from(v[2]) << 64) | u128::from(v[3]);
        let mut g = Self {
            state: 0,
            inc: (initseq << 1) | 1,
            has_u32: false,
            u32_buf: 0,
        };
        g.step();
        g.state = g.state.wrapping_add(initstate);
        g.step();
        g
    }

    fn step(&mut self) {
        self.state = self.state.wrapping_mul(PCG_MULT).wrapping_add(self.inc);
    }

    pub fn next_u64(&mut self) -> u64 {
        self.step();
        let hi = (self.state >> 64) as u64;
        let lo = self.state as u64;
        (hi ^ lo).rotate_right((self.state >> 122) as u32)
    }

    pub fn next_u32(&mut self) -> u32 {
        if self.has_u32 {
            self.has_u32 = false;
            return self.u32_buf;
        }
        let n = self.next_u64();
        self.has_u32 = true;
        self.u32_buf = (n >> 32) as u32;
        n as u32
    }

    /// `rng.random()`
    pub fn random(&mut self) -> f64 {
        (self.next_u64() >> 11) as f64 * (1.0 / 9_007_199_254_740_992.0)
    }

    /// `rng.uniform(low, high)`
    pub fn uniform(&mut self, low: f64, high: f64) -> f64 {
        low + (high - low) * self.random()
    }

    /// Lemire's bounded draw for a range of `rng + 1` values (numpy `random_bounded_uint64`, unmasked).
    fn bounded(&mut self, rng: u64) -> u64 {
        if rng == 0 {
            return 0;
        }
        if rng <= 0xffff_ffff {
            if rng == 0xffff_ffff {
                return u64::from(self.next_u32());
            }
            let excl = (rng + 1) as u32;
            let mut m = u64::from(self.next_u32()) * u64::from(excl);
            let mut left = m as u32;
            if left < excl {
                let threshold = excl.wrapping_neg() % excl;
                while left < threshold {
                    m = u64::from(self.next_u32()) * u64::from(excl);
                    left = m as u32;
                }
            }
            return m >> 32;
        }
        if rng == u64::MAX {
            return self.next_u64();
        }
        let excl = rng + 1;
        let mut m = u128::from(self.next_u64()) * u128::from(excl);
        let mut left = m as u64;
        if left < excl {
            let threshold = excl.wrapping_neg() % excl;
            while left < threshold {
                m = u128::from(self.next_u64()) * u128::from(excl);
                left = m as u64;
            }
        }
        (m >> 64) as u64
    }

    /// `rng.integers(low, high)` (high excluded). Panics when high <= low, as numpy raises.
    pub fn integers(&mut self, low: i64, high: i64) -> i64 {
        assert!(high > low, "low >= high");
        let rng = (high as i128 - low as i128 - 1) as u64;
        (low as i128 + i128::from(self.bounded(rng))) as i64
    }

    /// `rng.choice(n)` / `rng.choice(seq)` with replacement and no p: an index in 0..n.
    pub fn choice_index(&mut self, n: usize) -> usize {
        self.integers(0, n as i64) as usize
    }

    /// `rng.choice(n, p=p)`: an index drawn from the weights (cdf normalised by its last value).
    pub fn choice_weighted(&mut self, p: &[f64]) -> usize {
        let mut cdf = Vec::with_capacity(p.len());
        let mut acc = 0.0;
        for &w in p {
            acc += w;
            cdf.push(acc);
        }
        let last = *cdf.last().unwrap_or(&1.0);
        for c in &mut cdf {
            *c /= last;
        }
        let u = self.random();
        cdf.partition_point(|&c| c <= u) // searchsorted(side="right")
    }

    /// numpy `random_interval(max)`: masked rejection sampling in 0..=max.
    fn interval(&mut self, max: u64) -> u64 {
        if max == 0 {
            return 0;
        }
        let mut mask = max;
        for s in [1, 2, 4, 8, 16, 32] {
            mask |= mask >> s;
        }
        if max <= 0xffff_ffff {
            loop {
                let v = u64::from(self.next_u32()) & mask;
                if v <= max {
                    return v;
                }
            }
        }
        loop {
            let v = self.next_u64() & mask;
            if v <= max {
                return v;
            }
        }
    }

    /// `rng.random(dtype=np.float32)`: next_uint32 >> 8 scaled by 2^-24.
    pub fn random_f32(&mut self) -> f32 {
        (self.next_u32() >> 8) as f32 * (1.0 / 16_777_216.0)
    }

    /// `rng.standard_normal()`: numpy's 256-box ziggurat (tables in np_ziggurat.rs).
    pub fn standard_normal(&mut self) -> f64 {
        use crate::np_ziggurat::{FI_DOUBLE, KI_DOUBLE, WI_DOUBLE};
        const R: f64 = 3.654_152_885_361_008_8;
        const INV_R: f64 = 0.273_661_237_329_758_27;
        loop {
            let mut r = self.next_u64();
            let idx = (r & 0xff) as usize;
            r >>= 8;
            let sign = r & 1;
            let rabs = (r >> 1) & 0x000f_ffff_ffff_ffff;
            let mut x = rabs as f64 * WI_DOUBLE[idx];
            if sign == 1 {
                x = -x;
            }
            if rabs < KI_DOUBLE[idx] {
                return x;
            }
            if idx == 0 {
                loop {
                    let xx = -INV_R * (-self.random()).ln_1p();
                    let yy = -(-self.random()).ln_1p();
                    if yy + yy > xx * xx {
                        return if (rabs >> 8) & 1 == 1 {
                            -(R + xx)
                        } else {
                            R + xx
                        };
                    }
                }
            }
            if (FI_DOUBLE[idx - 1] - FI_DOUBLE[idx]) * self.random() + FI_DOUBLE[idx]
                < (-0.5 * x * x).exp()
            {
                return x;
            }
        }
    }

    /// `rng.normal(loc, scale)`
    pub fn normal(&mut self, loc: f64, scale: f64) -> f64 {
        loc + scale * self.standard_normal()
    }

    /// `rng.shuffle(list)` (1-d).
    pub fn shuffle<T>(&mut self, xs: &mut [T]) {
        for i in (1..xs.len()).rev() {
            let j = self.interval(i as u64) as usize;
            xs.swap(i, j);
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn known_first_draws() {
        // np.random.default_rng(0).random() == 0.6369616873214543
        let mut g = Generator::default_rng(0);
        assert_eq!(g.random(), 0.636_961_687_321_454_3);
    }
}
