# Project Miner

We are investigating Bitcoin mining on Keith's desktop and exploring how to implement the hashing datapath in VHDL. Track throughput in double hashes per second and efficiency in joules per terahash.

## Project roadmap

Work through the CPU experiments first. Record correctness, hash rate, temperatures and power under comparable workloads at each stage.

1. Develop a hand-optimized x86-64 assembly hashing kernel for the Ryzen 9 5900X.
2. Compare it against the existing C++ SHA-NI implementation using identical nonce ranges.
3. Optimize thread placement across the Ryzen's two CCDs.
4. Benchmark native Windows versus WSL using the same hashing kernel.
5. Test a minimal bootable Linux environment.
6. Consider bare-metal development if the measurements justify it.
7. Add the Radeon RX 6650 XT using OpenCL. Verify GPU results against the CPU reference, benchmark the GPU independently, then run both together on disjoint nonce ranges.

The CPU-only target is 500 MH/s. Track combined CPU and GPU throughput separately. GPU work can proceed once the bare-metal decision is made.

## Desktop baseline

The supplied Windows inventory reports an AMD Ryzen 9 5900X (12 cores, 24 threads), Radeon RX 6650 XT with an AMD OpenCL driver, MSI B550 Gaming Gen3 motherboard and two 16 GiB DDR4 modules configured at 2133 MT/s. Storage includes a 2 TB NVMe SSD and a 1 TB SATA SSD.

The desktop can run simulations. An FPGA target remains open. For a hardware reference, the [Antminer S21](https://m.bitmain.com/product/detail?pid=000202309271313498254Xvbhsva0713) is rated at 200 TH/s and 3500 W, or 17.5 J/TH.

## Bitcoin mining datapath

A mining ASIC searches candidate 80-byte block headers. It changes the final four bytes (nonce), hashes the header twice with SHA-256 and reports qualifying candidates. Interpret the final digest as a little-endian integer for comparison with the Bitcoin target. Equality qualifies. Pools can set an easier share target.

Padding splits the first hash into two 512-bit blocks. Cache the state after the first block while its bytes stay fixed. Each nonce then costs two compressions, one for the remaining header bytes and padding and one for the padded 32-byte digest. Each compression takes 64 rounds followed by adding the starting state back word by word.

See the [Bitcoin mining guide](https://developer.bitcoin.org/devguide/mining.html) and [NIST FIPS 180-4, section 6.2](https://doi.org/10.6028/NIST.FIPS.180-4).

## Single-round schematic

[sha256_round.vhd](sha256_round.vhd) implements this combinational circuit. Every wire carries 32 bits. Adders discard carry out. Fixed right rotations are wire permutations. The XOR of three rotations forms each upper-case sigma function.

```mermaid
flowchart LR
    E[e] --> S1["Σ1 rotations 6, 11, 25"]
    E --> Ch[Choose]
    F[f] --> Ch
    G[g] --> Ch
    Ch --> T1["T1 add"]
    S1 --> T1
    H[h] --> T1
    K[Round constant] --> T1
    W[Schedule word] --> T1
    A[a] --> S0["Σ0 rotations 2, 13, 22"]
    A --> Maj[Majority]
    B[b] --> Maj
    C[c] --> Maj
    Maj --> T2["T2 add"]
    S0 --> T2
    T1 --> X[Add]
    T2 --> X
    X --> AO[a_o]
    T1 --> Y[Add]
    D[d] --> Y
    Y --> EO[e_o]
```

Direct wires copy (a,b,c,e,f,g) to (b_o,c_o,d_o,f_o,g_o,h_o). Choose uses each bit of e to select f when set and g otherwise. Majority returns the majority bit across a, b and c.

## Research log

### 2026-12-07

Recorded the hardware inventory and first round design. Simulation, synthesis and desktop measurements are pending.

1. Verify the round against a known intermediate state. Add registers, a round counter, constants, message scheduling and feed-forward addition. Check complete hashes against published vectors.
2. Verify nonce scanning and byte order against a historical Bitcoin header. Compare iterative and pipelined designs by clock rate, area and completed double hashes per second.
3. Measure CPU and GPU separately and together. Record idle and loaded wall power, electricity tariff and fees. Use incremental watts if the desktop would already be running. Track direct Bitcoin mining separately from other workloads paid in BTC.
## Tracing a hash through the circuit

SHA-256 processes 64-byte blocks. Append a one bit, enough zero bits to leave 64 bits at the end of a block, then the original bit length as a big-endian integer. Read each block as sixteen big-endian words W[0..15]. Expand to 64 words using addition modulo 2^32.

    s0(x) = ROTR7(x) XOR ROTR18(x) XOR SHR3(x)
    s1(x) = ROTR17(x) XOR ROTR19(x) XOR SHR10(x)
    W[t] = s1(W[t-2]) + W[t-7] + s0(W[t-15]) + W[t-16]

SHR shifts in zeros. ROTR wraps bits around. A rolling buffer of sixteen words suffices. These lowercase functions generate schedule words. The uppercase functions in the schematic mix the working state.

### Round zero check using ASCII abc

The padded block begins with 61626380 and ends with 00000018 (24 bits). All intervening words are zero. The following hexadecimal values give a simulation checkpoint for the round entity.

    a..d in   6a09e667 bb67ae85 3c6ef372 a54ff53a
    e..h in   510e527f 9b05688c 1f83d9ab 5be0cd19
    W[0]      61626380     K[0] 428a2f98
    T1        54da50e8     T2   08909ae5
    a..d out  5d6aebcd 6a09e667 bb67ae85 3c6ef372
    e..h out  fa2a4622 510e527f 9b05688c 1f83d9ab

After round 63 add the eight initial words back independently. The SHA-256 digest of abc is
`ba7816bf8f01cfea414140de5dae2223b00361a396177a9cb410ff61f20015ad`.

### Applying this to a Bitcoin header

The second header block starts with the last four Merkle root bytes, timestamp, compact target and nonce (W[0..3]). W[4] is 80000000, W[5..14] are zero and W[15] is 00000280 (640 bits). Serialize the nonce little-endian before reading it as a SHA word. Numeric nonce 1 gives W[3] = 01000000.

With other fields fixed, rounds 0 through 2 are identical across nonces. Cache their output as well as the original midstate needed for feed-forward. Round 3 first consumes the nonce. For the outer hash restart from the standard initial words, use the raw inner digest as W[0..7], set W[8] to 80000000, clear W[9..14] and set W[15] to 00000100 (256 bits).

For target T, a uniformly distributed hash succeeds with probability (T+1)/2^256. A near miss gives no known advantage on the next attempt. Once the nonce range is exhausted, change eligible header data or update the coinbase extra nonce and recompute the Merkle root. Refresh cached results whenever their inputs change.
### FPGA board research

No board is currently available locally. The [Digilent Cmod A7-35T](https://digilent.com/shop/cmod-a7-35t-breadboardable-artix-7-fpga-module/) is a candidate at a listed USD 107. Its onboard USB programming and UART interfaces let the desktop load the design, send work and receive results. Stock is unconfirmed.

Before purchase, simulate a known header and synthesize an iterative core targeting the Artix-7 35T in Vivado. Check utilization and timing before deciding how many rounds to replicate. Start with a local nonce counter so USB traffic scales with jobs and results.
### Ryzen CPU experiment

Prioritize a desktop baseline before choosing FPGA hardware. Detect SHA extensions at runtime. Compare a portable reference with a SHA-instruction implementation using the same cached midstate. First verify both against a historical header. Assign disjoint nonce ranges and count completed double hashes. Change jobs at nonce exhaustion.

Measure 1, 6, 12 and 24 workers, distributing the first 12 across physical cores. Repeat after warmup and record median MH/s, wall watts and desktop responsiveness. Compare throughput per watt as well as peak throughput. The CPU implementation can verify future VHDL outputs. See measured results below.
## Running the offline CPU benchmark

From the project directory in Ubuntu with GCC and C++20 support, run

    g++ -std=c++20 -O3 -Wall -pthread miner.cpp -o /tmp/miner-bench
    /tmp/miner-bench

[miner.cpp](miner.cpp) checks the complete Bitcoin genesis hash and searches a fixed range centered on nonce 2083236893. Each worker takes every Nth nonce starting at its worker index. All workers finish the range even after a match. The fast rejection test requires the highest word to be zero because this particular target starts with zero. General targets need a corresponding check. This historical replay performs no network or wallet operations.

Ryzen 9 5900X under WSL, December 7, 2026. Single-worker runs cover 12 million candidates, multi-worker runs 240 million. Rates count completed double hashes with midstate reuse. SHA-NI uses hardware round and message schedule instructions when available.

| Implementation | Workers | MH/s |
|---|---:|---:|
| Scalar, one run | 1 | 2.85 |
| SHA-NI, median of three | 1 | 13.79 |
| SHA-NI, median of three | 6 | 80.70 |
| SHA-NI, median of three | 12 | 156.41 |
| SHA-NI, median of three | 24 | 241.61 |

All scans found the expected nonce. Timing includes worker startup and uses OS scheduling without affinity. These short runs establish throughput. Sustained speed and wall power remain unmeasured. Next experiment: interleave independent candidates to overlap round instruction latency.
## Paired SHA-NI results

The same command now benchmarks both paths. Each paired worker takes two adjacent nonces and advances by twice the worker count. Both benchmark sizes are even. The compiler can overlap independent SHA instructions across the two unrolled chains. The inner digest stays in vector form. Only the most significant target word is extracted after the outer rounds. A zero triggers scalar recomputation and full target comparison.

Medians of three alternating trials in MH/s on the same desktop:

| Workers | Original SHA-NI | Paired |
|---:|---:|---:|
| 1 | 13.67 | 34.69 |
| 6 | 80.38 | 176.51 |
| 12 | 154.70 | 297.65 |
| 24 | 253.32 | 432.48 |

The paired filter matched scalar high words on 2048 inputs and every scan recovered the genesis nonce. The 24-worker paired trials lasted about 0.55 seconds each. The 70.7% improvement includes all changes together. Longer runs are needed for thermal and power comparisons.
## 500 MH/s experiment and thermal monitoring

The experimental paired path skips the last two outer rounds because H64 equals F62. The low lane already contains that word and still needs the original H added. The paired scan now has a dedicated SHA-enabled loop. Passing 24 to the executable selects three paired trials with 24 workers on SHA-capable hosts.

Discard overlapping trials. The last established median remains 432.48 MH/s. Before further load testing, capture timestamped CPU die temperatures and thermal throttle status alongside throughput. WSL exposes no hwmon sensors here. Windows performance limits alone cannot establish thermal throttling. AIDA64 Extreme is installed on the Windows host.
## Monitored Ryzen run

Enable AIDA64 registry sensor export. Build the paired executable in Ubuntu with
`g++ -O3 -std=c++20 -pthread miner.cpp -o /tmp/miner-opt`.
Run monitor.ps1 from Windows PowerShell with -Runs 15 -Workers 24. If using a local Windows copy, supply -LogDir pointing to the project. Each batch contains three scans. The script samples CPU diode and chiplet temperatures, fan RPM, package watts and Windows performance counters. Missing temperature readings or samples at 88 C or higher prevent the next batch. The current batch finishes. Registry readings may lag or repeat.

The December 7 run (thermal-20261207-215734.csv and companion .csv.txt) recorded 45 scans, median 427.03 MH/s and peak 447.50 MH/s. Sampled maxima were 80 C diode, 81/78 C chiplets and 166.89 W package. Windows reported 100 percent limit and zero flags throughout. Direct Ryzen thermal throttling status was unavailable. This short test fell below 500 MH/s. Skipping the last two rounds showed no clear gain over the previous median.
## CPU-first experiments

Prioritize 500 MH/s on the Ryzen. GPU work is deferred. Rebuild before using monitor.ps1. Its -Rounds switch runs eight independent instruction chains per worker with no message schedule. The equivalent Ubuntu invocation is /tmp/miner-opt 24 rounds.

Three short probes gave a median 43.973 billion SHA256RNDS2 instructions/s. Caching the first two inner rounds per worker leaves 62 such instructions per candidate. At 500 MH/s this requires 31 billion/s plus message scheduling, data movement and control. The probe is an isolated reference, not a prediction of achievable mining speed.

With caching, 12 monitored scans returned the genesis nonce and passed the scalar filter checks. Median 425.31 MH/s, peak 442.55 MH/s, maximum sampled diode 77 C, chiplet 78 C, package 170.38 W. Windows limit flags remained zero. The prior 427.03 median is essentially unchanged. Compare schedule instruction ordering and register spills next. Logs end in 220236 (probe) and 220238 (scan).
## Interleaving and register pressure

Compile with -DMINER_LANES=2, 3 or 4 (one value per build). For example, build with -DMINER_LANES=3 -o /tmp/miner-3 and run monitor.ps1 -Build 3 -Runs 2. The default remains two lanes. Both fixed benchmark ranges divide evenly by all supported widths.

Six scans per width, 24 workers, GCC -O3. Static counts below are disassembled batchFilter instructions referencing both XMM registers and the stack pointer. They indicate register pressure and are not hardware event counts.

| Lanes | Median MH/s | Stack references |
|---:|---:|---:|
| 2 | 426.53 | 2 |
| 3 | 399.01 | 174 |
| 4 | 373.20 | 506 |

A temporary two-lane variant moved SHA256MSG1 two schedule groups earlier, after the final alignment use. Nine scans gave 426.34 MH/s median. Retained the simpler original ordering. Across those 27 scans, sampled peaks were 77 C diode, 79 C chiplet and 168.82 W package. Windows limit flags stayed zero. All scans recovered the genesis nonce. Logs are in thermal-*-20261207-2204*.csv and thermal-schedule-20261207-220508.csv with matching text outputs.

Next investigate instruction scheduling inside the two-lane kernel and compare against the same compiler baseline under alternating runs.
## Hand-written x86-64 kernel and comparison

Roadmap steps 1 and 2 completed. The next experiment is thread placement. Keep C++ as the default because the measured medians were effectively tied.

Build both variants in Ubuntu:

    g++ -O3 -Wall -std=c++20 -pthread miner.cpp -o /tmp/miner-opt
    g++ -O3 -Wall -std=c++20 -pthread -DMINER_ASM miner.cpp sha_pair.S -o /tmp/miner-asm

Run monitor.ps1 with -Build opt or -Build asm on Windows. Both use 24 workers by default. For an unmonitored offline check invoke either executable with a worker count, e.g. /tmp/miner-asm 1.

[sha_pair.S](sha_pair.S) uses the System V AMD64 calling convention and requires SHA and SSSE3. It specializes the genesis header tail, keeps two rolling schedules in XMM registers and interleaves round instructions. It returns the two raw final H words for filtering. The C++ caller recomputes possible hits with the scalar implementation and checks the full target. A native Windows port must account for the different ABI and nonvolatile vector registers.

On December 7 we ran batches in C++, assembly, assembly, C++, assembly, C++, C++, assembly order. Each batch contained three timed scans of 240 million candidates. Both paths passed the 2048 scalar high-word comparisons before each scan and recovered nonce 2083236893 every time.

| Kernel | Median MH/s | Peak MH/s |
|---|---:|---:|
| C++ intrinsics | 434.13 | 449.92 |
| Assembly | 434.08 | 442.15 |

These are short scans. Peak samples across the comparison were 77 C diode, 79 C hottest chiplet and 172.08 W package. Windows limit flags stayed zero. Direct thermal throttling status was unavailable. See thermal logs with timestamps 221220 through 221235 and their companion text outputs.
## Worker placement and native build

Windows CPU sets report separate last-level caches for logical processors 0–11 and 12–23. WSL exposes adjacent SMT pairs and one virtual L3 covering 0–23. Linux affinity controls virtual placement. Physical CCD placement still needs a native run.

Rebuild /tmp/miner-opt using the C++ command above. Pass one distinct CPU per worker as a comma-separated second argument, or omit it for automatic placement. In PowerShell the monitored 22-worker configuration is:

    .\monitor.ps1 -Workers 22 -Cpus ((0..10)+(12..22))

The initial WSL sweep covered 12, 20, 22 and 24 workers. In a separate balanced follow-up (12 scans per configuration), pinned 22 workers gave 443.81 MH/s median and 450.16 peak. Pinned 24 gave 432.82 median and 455.17 peak. Prefer 22 for further testing on this machine. The default stays automatic for portability. Across 54 short scans, peak diode was 78 C, hottest chiplet 80 C and package power 171.01 W. Windows limit flags remained zero. Logs start with thermal-wsl-opt-20261207-2216.

For native testing compile in x64 Visual Studio Developer PowerShell:

    cl /O2 /EHsc /std:c++20 "/Fo$env:TEMP\miner-opt.obj" "/Fe$env:TEMP\miner-opt.exe" miner.cpp
    .\monitor.ps1 -Native -Workers 12 -Cpus (0..11)

Repeat with 12..23 and the even CPUs across both groups. Windows Code Integrity event 3077 blocked the unsigned native executable. Native correctness and performance remain unverified pending a policy-approved build. MSVC ignores GCC unroll pragmas, so cross-platform times also reflect compiler differences.
## December 8 native results

Windows now runs the native executable. All 18 scans recovered the genesis nonce. Three-run medians in MH/s with MSVC were 86.02 on CPUs 0–11, 86.10 on 12–23, and 112.57 on one logical processor per physical core. Spreading 12 workers across both CCDs gained about 31%. With 24 workers Windows reached 146.98 automatic and 131.91 pinned. WSL GCC reached 419.36 pinned. Different compilers and loop unrolling confound the OS comparison. Compare equivalent generated kernels next. Logs span 200250 through 200340.
## Matched Windows and WSL assembly

Run build-windows-asm.ps1 in x64 Visual Studio Developer PowerShell. It uses Ubuntu GCC and objcopy to package the shared kernel as COFF, then links the Windows calling-convention adapter with MSVC. When running a local copy of the script, pass the Ubuntu project path via -Project. Build the Linux assembly executable using the earlier g++ command. Use monitor.ps1 -Build asm -Cpus (0..23) and add -Native for Windows.

The December 8 comparison verified the same 3459-byte code and constant sequence in both linked binaries. Four batches per platform, three scans per batch, 240 million candidates per scan, 24 pinned workers. The order was Windows, WSL, WSL, Windows, WSL, Windows, Windows, WSL. All scans passed the reference checks and recovered the genesis nonce.

| Platform | Median MH/s | Peak MH/s |
|---|---:|---:|
| Windows assembly | 392.67 | 419.20 |
| WSL assembly | 449.89 | 458.48 |

Peak sampled diode 73 C, chiplet 75 C, package 175.35 W. Windows limit flags stayed zero. Logs span 201246–201303. The Windows adapter saves nonvolatile registers on each pair. Host and guest scheduling, calling conventions and surrounding compiler output still differ. These short timings cannot isolate virtualization overhead.
## Assembly nonce loop

The assembly builds now scan an entire worker range per call. ScanState holds the packed midstate, cached rounds, nonce stride and remaining pair count. The kernel returns on exhaustion or a zero high word in either lane. C++ checks both candidates against the complete genesis target and resumes after that pair. This filter assumes the fixed genesis target and even benchmark sizes. Windows saves nonvolatile registers once per range call.

Use the existing assembly build commands and monitor.ps1 -Build asm. The temporary -Build pair comparison used archived pre-change binaries. Both new executables contain the identical 3507-byte kernel and constants. Tests cover both lanes, resuming a strided search, exhaustion and scalar high-word agreement.

December 8 logs 201814 through 201849 cover 48 successful scans, alternating builds and platforms with 24 pinned workers, 12 scans per configuration.

| Platform | Previous median | Range median | Range peak |
|---|---:|---:|---:|
| Windows | 344.26 | 368.55 | 423.68 |
| WSL | 418.90 | 413.35 | 430.67 |

Rates are MH/s. Windows gained 7.1 percent. WSL fell 1.3 percent in this short comparison. Both baselines varied from earlier sessions. The remaining gap cannot be assigned to scheduling from this experiment alone. Peak sampled diode 77 C, chiplet 80 C and package 173.71 W. Windows limit flags stayed zero.
## Native Ubuntu SSD

Use the MSI one-time boot menu (F11) and select the external Samsung UEFI entry. At first boot set the local password and log in as keith. Use Ethernet or run nmtui to configure Wi-Fi. Run codex login --device-auth to sign in using another browser, then start codex from ~/Miner. The project files carry the research history.

Run ./run_benchmarks.sh from ~/Miner for the native Linux assembly baseline. It tests automatic scheduling with 12, 22 and 24 workers in both orders, records lscpu and kernel details, and samples k10temp every half second. It terminates the benchmark if a sampled temperature reaches 88 C. Logs stay in ~/Miner on the SSD. Use sudo poweroff before disconnecting the drive.

## Native Ubuntu results

Two runs on Ubuntu 22.04 (6.5.0-18-generic), automatic scheduling, 36 scans. Each recovered the genesis nonce. Median/peak in MH/s were 430.00/441.14 at 12 workers, 457.34/462.73 at 22, and 480.22/496.45 at 24. Peak Tctl was 72.875 C and hottest CCD was 75 C. The 24-worker native peak was 7.97 percent above the prior WSL record of 458.48 MH/s. Different scheduling, builds and run conditions prevent isolating virtualization overhead. Logs are linux-20261209-200332 and linux-20261209-200401.
## Native benchmark v2

Build with bash build_v2.sh or use the prebuilt v2 folder on Storage Drive under Miner-test. Open a terminal in that folder and run python3 bench_v2.py. Keep the folder writable for the results ZIP. The runner copies executables to a temporary Linux directory.

The suite screens the baseline, 64-byte loop alignment and early message scheduling across 11 placements in forward and reverse randomized order. It repeats the highest median configuration against automatic 24-worker baseline in balanced order. Each launch validates three genesis scans. Compare confirm rows in summary.csv. These are repeated short scans. The reserve-core case leaves one core free of miner workers. Frequency is the mean reported scaling frequency across available CPUs. Package watts require readable Linux powercap energy counters. Blank fields indicate missing readings. Sampling stops the current process at 88 C. No BIOS or governor changes are made.