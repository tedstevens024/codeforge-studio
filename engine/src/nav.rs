//! Grid navigation for scripts: cf.find_path(x1, z1, x2, z2, opts) -> { {x=, z=}, ... } or nil.
//!
//! The obstacles are the same hit boxes cf.raycast uses (every visible mesh). A box blocks a cell when
//! it overlaps the agent's height band (feet + step .. head) and its footprint, grown by the agent
//! radius, covers the cell. A* runs over 8-connected cells (no corner cutting), then the path is
//! shortened with line-of-sight checks, so agents walk straight where they can.

use crate::lua_runtime::HitBox;
use std::cmp::Ordering;
use std::collections::BinaryHeap;

#[derive(Clone, Debug)]
pub struct NavOpts {
    /// Cell size in metres (default 0.5).
    pub cell: f32,
    /// Agent radius in metres (default 0.4).
    pub radius: f32,
    /// Height of the floor the agent walks on (default 0).
    pub floor_y: f32,
    /// Agent height (default 1.8).
    pub height: f32,
    /// Boxes lower than floor_y + step are walked over (default 0.35).
    pub step: f32,
    /// Extra search area around start/goal in metres (default 24).
    pub margin: f32,
}

impl Default for NavOpts {
    fn default() -> Self {
        NavOpts { cell: 0.5, radius: 0.4, floor_y: 0.0, height: 1.8, step: 0.35, margin: 24.0 }
    }
}

/// Largest grid side (cells). 200 x 200 = 40k cells keeps a search well under a millisecond.
const MAX_SIDE: usize = 200;

#[derive(Copy, Clone, PartialEq)]
struct Node {
    f: f32,
    i: usize,
}
impl Eq for Node {}
impl Ord for Node {
    fn cmp(&self, o: &Self) -> Ordering {
        o.f.partial_cmp(&self.f).unwrap_or(Ordering::Equal)
    }
}
impl PartialOrd for Node {
    fn partial_cmp(&self, o: &Self) -> Option<Ordering> {
        Some(self.cmp(o))
    }
}

pub fn find_path(boxes: &[HitBox], accept: &dyn Fn(&str) -> bool, start: [f32; 2], goal: [f32; 2], o: &NavOpts) -> Option<Vec<[f32; 2]>> {
    let mut cell = o.cell.max(0.1);
    let lo = [start[0].min(goal[0]) - o.margin, start[1].min(goal[1]) - o.margin];
    let hi = [start[0].max(goal[0]) + o.margin, start[1].max(goal[1]) + o.margin];
    // Grow the cells for long trips so the grid stays inside MAX_SIDE.
    let span = (hi[0] - lo[0]).max(hi[1] - lo[1]);
    if span / cell > MAX_SIDE as f32 {
        cell = span / MAX_SIDE as f32;
    }
    let w = ((hi[0] - lo[0]) / cell).ceil() as usize + 1;
    let h = ((hi[1] - lo[1]) / cell).ceil() as usize + 1;
    let mut blocked = vec![false; w * h];

    let band_lo = o.floor_y + o.step;
    let band_hi = o.floor_y + o.height;
    for b in boxes {
        if !accept(&b.root) {
            continue;
        }
        // World-space AABB of the oriented box.
        let mut ext = [0.0f32; 3];
        for k in 0..3 {
            ext[k] = (0..3).map(|i| b.axes[i][k].abs() * b.half[i]).sum();
        }
        if b.center[1] + ext[1] < band_lo || b.center[1] - ext[1] > band_hi {
            continue;
        }
        let x0 = ((b.center[0] - ext[0] - o.radius - lo[0]) / cell).floor().max(0.0) as usize;
        let x1 = ((b.center[0] + ext[0] + o.radius - lo[0]) / cell).ceil().min((w - 1) as f32) as isize;
        let z0 = ((b.center[2] - ext[2] - o.radius - lo[1]) / cell).floor().max(0.0) as usize;
        let z1 = ((b.center[2] + ext[2] + o.radius - lo[1]) / cell).ceil().min((h - 1) as f32) as isize;
        if x1 < 0 || z1 < 0 {
            continue;
        }
        for z in z0..=(z1 as usize) {
            for x in x0..=(x1 as usize) {
                blocked[z * w + x] = true;
            }
        }
    }

    let to_cell = |p: [f32; 2]| -> (usize, usize) {
        (
            (((p[0] - lo[0]) / cell).round().max(0.0) as usize).min(w - 1),
            (((p[1] - lo[1]) / cell).round().max(0.0) as usize).min(h - 1),
        )
    };
    let to_world = |x: usize, z: usize| -> [f32; 2] { [lo[0] + x as f32 * cell, lo[1] + z as f32 * cell] };
    // Standing inside an obstacle's padding (pushed against a wall): use the nearest free cell.
    let nearest_free = |c: (usize, usize)| -> Option<(usize, usize)> {
        if !blocked[c.1 * w + c.0] {
            return Some(c);
        }
        for r in 1..=6isize {
            for dz in -r..=r {
                for dx in -r..=r {
                    let (x, z) = (c.0 as isize + dx, c.1 as isize + dz);
                    if x >= 0 && z >= 0 && (x as usize) < w && (z as usize) < h && !blocked[z as usize * w + x as usize] {
                        return Some((x as usize, z as usize));
                    }
                }
            }
        }
        None
    };
    let s = nearest_free(to_cell(start))?;
    let g = nearest_free(to_cell(goal))?;
    let si = s.1 * w + s.0;
    let gi = g.1 * w + g.0;

    let mut cost = vec![f32::INFINITY; w * h];
    let mut from = vec![usize::MAX; w * h];
    let mut open = BinaryHeap::new();
    let heur = |i: usize| -> f32 {
        let (dx, dz) = (((i % w) as f32 - g.0 as f32).abs(), ((i / w) as f32 - g.1 as f32).abs());
        dx.max(dz) + (std::f32::consts::SQRT_2 - 1.0) * dx.min(dz)
    };
    cost[si] = 0.0;
    open.push(Node { f: heur(si), i: si });
    let mut found = si == gi;
    while let Some(Node { i, .. }) = open.pop() {
        if i == gi {
            found = true;
            break;
        }
        let (x, z) = ((i % w) as isize, (i / w) as isize);
        for (dx, dz) in [(1, 0), (-1, 0), (0, 1), (0, -1), (1, 1), (1, -1), (-1, 1), (-1, -1)] {
            let (nx, nz) = (x + dx, z + dz);
            if nx < 0 || nz < 0 || nx >= w as isize || nz >= h as isize {
                continue;
            }
            let ni = nz as usize * w + nx as usize;
            if blocked[ni] {
                continue;
            }
            // No squeezing diagonally between two blocked cells.
            if dx != 0 && dz != 0 && (blocked[z as usize * w + nx as usize] || blocked[nz as usize * w + x as usize]) {
                continue;
            }
            let step = if dx != 0 && dz != 0 { std::f32::consts::SQRT_2 } else { 1.0 };
            let c = cost[i] + step;
            if c < cost[ni] {
                cost[ni] = c;
                from[ni] = i;
                open.push(Node { f: c + heur(ni), i: ni });
            }
        }
    }
    if !found {
        return None;
    }
    let mut cells = vec![gi];
    let mut cur = gi;
    while cur != si {
        cur = from[cur];
        cells.push(cur);
    }
    cells.reverse();

    // Line-of-sight shortening over the grid.
    let clear = |a: usize, b: usize| -> bool {
        let (ax, az) = ((a % w) as f32, (a / w) as f32);
        let (bx, bz) = ((b % w) as f32, (b / w) as f32);
        let n = ((bx - ax).abs().max((bz - az).abs()) * 2.0).ceil().max(1.0) as usize;
        (0..=n).all(|k| {
            let t = k as f32 / n as f32;
            let (x, z) = ((ax + (bx - ax) * t).round() as usize, (az + (bz - az) * t).round() as usize);
            !blocked[z * w + x]
        })
    };
    let mut out = vec![start];
    let mut anchor = 0;
    while anchor < cells.len() - 1 {
        let mut next = anchor + 1;
        for j in (anchor + 1..cells.len()).rev() {
            if clear(cells[anchor], cells[j]) {
                next = j;
                break;
            }
        }
        if next < cells.len() - 1 {
            out.push(to_world(cells[next] % w, cells[next] / w));
        }
        anchor = next;
    }
    out.push(goal);
    Some(out)
}

#[cfg(test)]
mod tests {
    use super::*;

    fn wall(name: &str, cx: f32, cz: f32, hx: f32, hz: f32) -> HitBox {
        HitBox { root: name.into(), part: String::new(), center: [cx, 1.0, cz], axes: [[1.0, 0.0, 0.0], [0.0, 1.0, 0.0], [0.0, 0.0, 1.0]], half: [hx, 1.0, hz] }
    }

    #[test]
    fn straight_line_when_open() {
        let p = find_path(&[], &|_| true, [0.0, 0.0], [10.0, 0.0], &NavOpts::default()).unwrap();
        assert_eq!(p.len(), 2);
    }

    #[test]
    fn walks_around_a_wall() {
        // Wall from z=-5 to z=5 at x=5: the path must go round an end.
        let boxes = vec![wall("wall", 5.0, 0.0, 0.25, 5.0)];
        let p = find_path(&boxes, &|_| true, [0.0, 0.0], [10.0, 0.0], &NavOpts::default()).unwrap();
        assert!(p.len() >= 3, "expected a detour, got {:?}", p);
        assert!(p.iter().any(|q| q[1].abs() > 5.0), "detour must pass a wall end: {:?}", p);
    }

    #[test]
    fn ignored_boxes_and_low_boxes_do_not_block() {
        let boxes = vec![wall("zombie_1", 5.0, 0.0, 0.25, 5.0)];
        let p = find_path(&boxes, &|n| !n.starts_with("zombie_"), [0.0, 0.0], [10.0, 0.0], &NavOpts::default()).unwrap();
        assert_eq!(p.len(), 2);
        let floor = HitBox { center: [5.0, -0.5, 0.0], half: [50.0, 0.5, 50.0], ..wall("floor", 0.0, 0.0, 1.0, 1.0) };
        let p = find_path(&[floor], &|_| true, [0.0, 0.0], [10.0, 0.0], &NavOpts::default()).unwrap();
        assert_eq!(p.len(), 2);
    }

    #[test]
    fn no_path_when_enclosed() {
        let boxes = vec![wall("n", 10.0, 3.0, 4.0, 0.25), wall("s", 10.0, -3.0, 4.0, 0.25), wall("e", 13.0, 0.0, 0.25, 4.0), wall("w", 7.0, 0.0, 0.25, 4.0)];
        assert!(find_path(&boxes, &|_| true, [0.0, 0.0], [10.0, 0.0], &NavOpts { radius: 0.3, ..NavOpts::default() }).is_none());
    }
}
