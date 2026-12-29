# Blood graph benchmark

Two programs build the same structurally hashed graph from 10 million AND requests, then compute logic levels. One is in Blood and one is in Rust. Matching checksums show that both built the same graph. The results are in the [prototype plan](../../../../plans/archive/first-prototype.md), WS1.

Run these commands in this directory. They need Blood 0.0.25 and Rust 1.100.1 or similar.

```sh
blood test
blood build aigspike.main -o build/blood-spike
rustc -C opt-level=3 -C overflow-checks=yes -C target-cpu=native main.rs -o build/rust-spike
```

Create `build/` first. Overflow checks are on in Rust because Blood always has them. On macOS, `/usr/bin/time -l` reports peak memory.
