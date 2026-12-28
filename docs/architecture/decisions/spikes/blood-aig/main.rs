use std::time::Instant;

/// An and-inverter graph. A literal is a node index times two, plus one if inverted.
struct Aig {
    fanin0: Vec<u32>,
    fanin1: Vec<u32>,
    table: Vec<u32>,
    mask: u64,
}

impl Aig {
    fn new(cap: usize, table_size: usize) -> Aig {
        Aig {
            fanin0: Vec::with_capacity(cap),
            fanin1: Vec::with_capacity(cap),
            table: touched_zeros(table_size),
            mask: table_size as u64 - 1,
        }
    }

    fn add_raw(&mut self, a: u32, b: u32) -> u32 {
        let idx = self.fanin0.len() as u32;
        self.fanin0.push(a);
        self.fanin1.push(b);
        idx * 2
    }

    fn and(&mut self, x: u32, y: u32) -> u32 {
        let (a, b) = (x.min(y), x.max(y));
        if a == 0 { return 0; }
        if a == 1 { return b; }
        if a == b { return a; }
        if a ^ b == 1 { return 0; }
        let key = ((a as u64) << 32) | b as u64;
        let mut h = (key.wrapping_mul(11400714819323198485) >> 32) & self.mask;
        loop {
            let e = self.table[h as usize];
            if e == 0 { break; }
            if self.fanin0[e as usize] == a && self.fanin1[e as usize] == b { return e * 2; }
            h = (h + 1) & self.mask;
        }
        let lit = self.add_raw(a, b);
        self.table[h as usize] = lit / 2;
        lit
    }
}

fn next_rand(s: u64) -> u64 {
    let x = s ^ (s << 13);
    let y = x ^ (x >> 7);
    y ^ (y << 17)
}

/// A zeroed vector whose memory pages have all been written, so page faults stay out of the timings.
fn touched_zeros(n: usize) -> Vec<u32> {
    let mut v = std::hint::black_box(vec![1; n]);
    v.fill(0);
    v
}

fn main() {
    let requests: u64 = 10_000_000;
    let inputs: u64 = 1024;
    let mut g = Aig::new((requests + inputs + 1) as usize, 1 << 25);
    let t0 = Instant::now();
    for _ in 0..inputs + 1 { g.add_raw(0, 0); }
    let mut s: u64 = 88172645463325252;
    for _ in 0..requests {
        let n = g.fanin0.len() as u64;
        let window = (n - 1).min(4096);
        s = next_rand(s);
        let i0 = n - 1 - (s & 4294967295) % window;
        let i1 = n - 1 - (s >> 33) % window;
        g.and((i0 * 2 + (s & 1)) as u32, (i1 * 2 + ((s >> 32) & 1)) as u32);
    }
    let t1 = Instant::now();
    let n = g.fanin0.len();
    let first_and = inputs as usize + 1;
    let mut level = touched_zeros(n);
    let mut depth = 0;
    let t2 = Instant::now();
    for i in first_and..n {
        let l0 = level[(g.fanin0[i] / 2) as usize];
        let l1 = level[(g.fanin1[i] / 2) as usize];
        let l = l0.max(l1) + 1;
        level[i] = l;
        depth = depth.max(l);
    }
    let t3 = Instant::now();
    let mut sum: u64 = 0;
    for i in first_and..n {
        sum = sum.wrapping_mul(31).wrapping_add(g.fanin0[i] as u64 ^ ((g.fanin1[i] as u64) << 20) ^ level[i] as u64);
    }
    println!("nodes={n} depth={depth} sum={sum} build_ms={} level_ms={}", (t1 - t0).as_millis(), (t3 - t2).as_millis());
}
