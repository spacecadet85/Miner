# Project Miner

Read README.md for the chronological research log, especially the final native Ubuntu and v2 sections. Update it as experiments proceed. Keith wants measured results, reproducible commands, and CPU optimization on native Linux first. Treat this folder as the working copy. Other Windows/WSL copies are independent snapshots.

Hardware: Ryzen 9 5900X, two six-core CCDs, 24 logical CPUs, 32 GiB RAM. GPU work on the RX 6650 XT is deferred. Windows work is closed. Bare metal is conditional on evidence. No FPGA is available.

Goal: exceed 500 MH/s CPU-only and establish repeatable sustained performance. This is an offline Bitcoin genesis header replay. Preserve scalar verification, both nonce lanes, resume behavior and target byte order. Count completed candidates. Distinguish peak, median and sustained throughput.

The December 9 native Ubuntu 22.04 baseline used automatic scheduling. At 24 workers the median was 480.22 MH/s and peak 496.45. Peak Tctl was 72.875 C and hottest CCD 75 C. Historical WSL peak was 458.48. Compiler and test conditions varied.

Next: check v2/results-* and the sibling Miner-test/v2 folder for existing results. Analyze confirmation rows first. If absent, run python3 v2/bench_v2.py on native Ubuntu after checking sensors. Rebuild after source changes with bash build_v2.sh. The runner compares baseline, aligned and early assembly variants across 11 placements, then retests the winner against automatic 24-worker baseline. Save logs and document findings. For promising changes perform longer confirmation runs.

Monitor k10temp throughout load tests. Keep the 88 C stop and stop on lost readings. Report missing power or throttling data explicitly. Avoid overlapping benchmarks. Prioritize software experiments and discuss firmware, OS or storage changes with Keith first.
Current priority supersedes the earlier GPU deferral. Keith wants 1 GH/s on the Radeon alone in native Linux. Check gpu-session logs and gpu-* results first. Run bash run_gpu.sh from the project directory. Keep the CPU reference for verification. Document the actual device, confirmation rate, temperatures and available power in README.md. Combined mining comes later.