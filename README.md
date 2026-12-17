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
## Native v2 results, December 10

Archived v2/results-20261210-050756. All 258 short scans recovered the genesis nonce. Confirmation medians over 30 scans each were 466.41 MH/s for early scheduling with 23 automatic workers and 448.025 for baseline with 24 automatic workers (+4.1%). Screening at 23 automatic workers gave 464.165 baseline and 469.84 early. All kernels favored 23 automatic workers by median. The suite peak was 480.79 with aligned auto-24. Historical peak remains 496.45. Maximum Tctl 82.25 C, CCD1 83.75 C, CCD2 80 C. Power and direct throttle status unavailable. Next compare both kernels at 23 and 24 workers under matched warmed-up conditions, logging effective clocks and power if available.
## Radeon GPU-only 1 GH/s experiment

From the shared Miner folder in native Ubuntu run bash run_gpu.sh. The launcher requests Ubuntu packages when dependencies are missing, enables Mesa radeonsi Rusticl for this process and logs device discovery and errors. A compatible hardware OpenCL driver is required. The timed path selects the first AMD GPU. Check its printed identity.

The kernel reuses the genesis midstate and expands rounds at build time. It checks the high word after 61 outer rounds and verifies returned candidates on the CPU. The runner compares 768 full hashes and shortened words with hashlib and tests genesis recovery for each supported group size. CPU OpenCL passed these checks in WSL. Native Radeon throughput remains unmeasured.

After warmup it screens work groups from 32 to 256, then times the best median group for 60 seconds. The rate counts completed double-hash attempts including dispatch and monitoring overhead. The offline nonce range wraps and repeats. CPU mining stays idle. Results are in gpu-*/summary.txt, device.txt and samples.csv with a separate gpu-session log. Missing GPU watts are blank. Temperature checks run between dispatches and stop subsequent work at 88 C or sensor loss. No direct throttle flag is collected.

## December 13, 2026 — Ubuntu GPU preflight

No earlier GPU session or result directory was present. On Ubuntu 22.04.4 the AMD display adapter appeared at PCI 2d:00.0 (1002:73ef). Before launch, Tctl read 33.125 C, GPU edge 52 C and GPU average power 22 W. These are spot readings before load. Direct throttle status and CPU package power were unavailable.

`bash run_gpu.sh` stopped during dependency setup (gpu-session-20261213-135526.log). This Codex sandbox exposes sysfs sensors but lacks /dev/dri, PyOpenCL, clinfo and an OpenCL vendor registration. It prevents sudo elevation. No packages changed. The isolated Python reference reproduced the genesis hash at nonce 2083236893 and rejected both adjacent nonces. OpenCL device identity, kernel verification, load temperatures, power and confirmation rate remain pending.

From a native Ubuntu terminal with render access, run `cd "/media/keith/Storage Drive/Miner" && bash run_gpu.sh`. Review any package prompts. Check the device line and 60-second confirmation in the new session log.

## December 13 — RX 6650 XT Clover build failure

Host log gpu-session-20261213-135834.log identifies AMD Radeon RX 6650 XT (navi23), Mesa Clover 23.2.1, LLVM 15.0.7 and kernel 6.8.0-149-generic. Compilation stopped before verification because Ubuntu libclc-15 lacks gfx1032-amdgcn-mesa-mesa3d.bc. No measured throughput, load temperatures, watts or throttle data.

## December 13 — Display blackout during verification

Do not retry on Clover. gpu-session-20261213-141516.log shows the experimental gfx1032 alias to tahiti bitcode was active. The RX 6650 XT failed during the first 256-item verification batch. Fence errors, event failure and a nonce 0 mismatch make the output unusable. gpu-reset-20261213-141618.log records the Python compute timeout and successful driver reset with loss of VRAM contents. The underlying cause remains unresolved. No timed run, load temperatures, power or throttle readings were recorded.

The launcher bypasses the experimental helper, which now exits if invoked. gpu_bench.py excludes Clover GPUs before context creation. CPU verification remains available. Review runtime options with Keith before changing the system or testing again.

## December 13 — Vulkan software verification

Run `bash run_vk_verify.sh` from Miner. This uses the installed 64-bit Mesa lavapipe ICD only and checks for a CPU device named llvmpipe before creating a logical device. It requires libvulkan.so.1 and a local Vulkan registry (vk.xml from the GNOME snap here). No OpenCL imports or driver modifications are needed. The wrapper disables Mesa's shader cache, monitors k10temp every 100 ms, stops at 88 C or lost readings and limits the process to 20 seconds.

genesis_spirv.py generates a Vulkan 1.0 compute shader using the existing constants and genesis midstate. vk_verify.py dispatches one invocation at a time and compares every digest byte to the hashlib reference before checking the little-endian target. Two passes succeeded on llvmpipe (LLVM 15.0.7, 256 bits). The logged repeat in vk-software-20261213-171818.log verified 2083236893, 0, 2083236892, 2083236894 and 4294967295. Only genesis met the target. Dispatch-boundary maxima were Tctl 40.625 C and hottest CCD 60 C. Power and throttle status were not collected.

The RX 6650 XT was idle for this test. Radeon Vulkan correctness, load temperatures and throughput remain unknown. No physical device is exposed in this sandbox. Before hardware testing, discuss a separate one-invocation RADV probe with Keith. A host timeout cannot guarantee display recovery from a driver hang. Keep Clover disabled.

## December 13 — opt-in Radeon Vulkan check

Save all work first. A GPU hang could still black out the desktop. Run `bash run_vk_verify.sh --radeon-one` once in the Ubuntu terminal. This selects the Mesa Radeon ICD, checks for RADV and PCI ID 1002:73ef, then requests exactly one genesis hash. It checks the full digest and target. Logs use vk-radeon-one-*.log. Do not retry a failed dispatch. With no argument the launcher still uses software only.

The software regression passed five cases (vk-software-20261213-172120.log). The sandbox hardware preflight stopped before submission because /dev/dri was unavailable (vk-radeon-one-20261213-172120.log). Physical verification remains pending. This probe does not measure throughput, power or throttle status.

## December 13 — first physical Vulkan pass

Host run `bash run_vk_verify.sh --radeon-one` in vk-radeon-one-20261213-172240.log selected AMD Radeon RX 6650 XT (RADV NAVI23). One dispatch at nonce 2083236893 matched the complete CPU reference digest and passed the little-endian target check. Sampled maxima in C were 56 edge, 59 junction, 58 GPU memory, 32.75 Tctl, 31.25 CCD1 and 53.75 CCD2. No throughput, power or throttle data were collected. Sustained stability remains untested. Next verify the full five-case software set on RADV with one submission at a time before introducing parallel batches.

## December 13 — five sequential Vulkan checks

Save work before running `bash run_vk_verify.sh --radeon-five` in the project folder. Each dispatch must finish and match hashlib and the expected target decision before the next starts. The sequence covers genesis, zero, both genesis neighbors and UINT32_MAX. Expect five verified hashes and a final PASS on RADV. Stop on any failure. The 88 C cutoff and lost-sensor stop remain active. Logs use vk-radeon-five-*.log.

Software passed 5/5 in vk-software-20261213-172349.log. Sandbox preflight vk-radeon-five-20261213-172349.log stopped before submission because no render node was visible. Physical five-case verification remains pending. No throughput, power or throttling measurements.

## December 13 — RADV five-case pass and parallel software check

Host log vk-radeon-five-20261213-172622.log confirms 5/5 sequential hashes on AMD Radeon RX 6650 XT (RADV NAVI23). Peak sampled C readings were edge 56, junction 59, memory 58, Tctl 41.75, CCD1 30 and CCD2 55. No throughput, power or throttle data.

The next test dispatches one 64-invocation workgroup with distinct input and output records. Each full digest is checked against hashlib for nonces 2083236861 through 2083236924 inclusive. Only lane 32 should meet the target. Run `bash run_vk_verify.sh --software-64` to reproduce the llvmpipe 64/64 pass in vk-software-64-20261213-172700.log. The original software suite also passed 5/5. Physical parallel verification is pending. Save work before running `bash run_vk_verify.sh --radeon-64` once. Stop on any error.

## December 13 — first parallel RADV pass

Host log vk-radeon-64-20261213-172753.log confirms 64/64 on the RX 6650 XT (RADV NAVI23). Sampled maxima in C were edge 48, junction 50, memory 50, Tctl 33.875, CCD1 32 and CCD2 55.5. No throughput, power or throttle data.

The new parallel shader uses GlobalInvocationId.x so workgroups access distinct records. One dispatch of 16 groups of 64 passed all 1,024 full digest and target checks with `bash run_vk_verify.sh --software-1024` (vk-software-1024-20261213-172821.log). Software regressions passed 64/64 and 5/5. Physical multi-group verification remains pending. Save work and run `bash run_vk_verify.sh --radeon-1024` once. Stop on failure.

## December 13 — RADV 1,024 pass and short timing probe

Host vk-radeon-1024-20261213-173107.log confirms 1,024/1,024 on the RX 6650 XT (RADV NAVI23). Sampled maxima in C were edge 53, junction 55, memory 54, Tctl 32, CCD1 34 and CCD2 53.5. No throughput, power or throttle data.

Run `bash run_vk_verify.sh --software-timed` to reproduce the software check (vk-software-timed-20261213-173141.log, 163,840/163,840 verified). The physical probe is opt-in via `bash run_vk_verify.sh --radeon-timed`. Save work first. Each of ten dispatches uses 256 groups of 64 with distinct inputs. Every full digest is checked before proceeding. The first dispatch warms up. Median, peak and aggregate rates cover nine timed dispatches (147,456 candidates), from host submission through fence completion including full output writes. Input preparation, CPU verification and sensor checks are outside those intervals. This does not measure sustained throughput. Spot samples of GPU power1_average may miss brief activity. Direct throttling status unavailable. Stop on failure.

## December 13 — first timed Radeon result

Host command `bash run_vk_verify.sh --radeon-timed` logged in vk-radeon-timed-20261213-173246.log. RX 6650 XT (RADV NAVI23) passed 163,840/163,840. Nine timed dispatches completed 147,456 candidates in 4,821,709 ns summed submit-to-fence time. Recomputed median 40.24, peak 41.56 and aggregate 30.58 MH/s. Five dispatches took 394–408 us and four took 665–750 us. Cause unknown. CPU verification between batches limits duty cycle. No sustained rate or efficiency conclusion.

Sampled maxima in C were edge 54, junction 57, memory 56, Tctl 39.5, CCD1 33.25 and CCD2 56.75. Highest sampled GPU power1_average was 22 W. Samples may miss short bursts. Direct throttling data unavailable.

Next compare 65,536 candidates per dispatch with the same shader, one warmup, nine timed batches and full checks. Software passed 655,360/655,360 with `bash run_vk_verify.sh --software-64k` (vk-software-64k-20261213-173316.log). Original software timing test also passed. Physical comparison pending via `bash run_vk_verify.sh --radeon-64k`. Save work first and stop on error.

## December 13 — 65,536 per Radeon dispatch and candidate scan

Host vk-radeon-64k-20261213-173423.log, RX 6650 XT RADV NAVI23, `bash run_vk_verify.sh --radeon-64k`. All 655,360 full digests verified. Nine timed batches completed 589,824 candidates in 10,582,401 ns summed submit-to-fence time. Median 63.38, peak 63.95 and aggregate 55.74 MH/s. Median rose 57.5% over the 16,384 case. These short runs cannot isolate dispatch overhead or establish sustained performance. Sampled maxima in C were edge 55, junction 58, memory 56, Tctl 51.875, CCD1 60.25 and CCD2 34.25. Highest sampled GPU average power 22 W. Direct throttle status unavailable.

The scan mode keeps the same ranges, dispatch sizes and timing boundaries. The shader generates nonces from one start word plus the global index. Only lanes with twelve leading zero target bits write a flag to their own precleared slot. The relaxed filter exercises multiple hits. The CPU recomputes every digest and checks each flag outside timing, applying the full little-endian genesis target to hits. This validates the filter, not every GPU digest byte. Software `bash run_vk_verify.sh --software-scan` passed 655,360 flags with 155 hits and one full target match in vk-software-scan-20261213-173508.log. The original full-output software test also passed. Save work before `bash run_vk_verify.sh --radeon-scan`. Stop on any error.

## December 13 — first Radeon candidate scan

Host run `bash run_vk_verify.sh --radeon-scan`, vk-radeon-scan-20261213-173601.log. RX 6650 XT RADV NAVI23 matched 655,360 flags, 155 filter hits and the genesis target. Nine measured batches completed 589,824 candidates in 3,207,558 ns summed submission-to-fence time. Median 183.10 MH/s (2.89 times the 64K full-output median), peak 232.37, aggregate 183.89. The change combines GPU nonce generation and filtered output. No sustained rate established. Peak sampled temperatures in C were edge 55, junction 58, memory 56, Tctl 48.25, CCD1 59.5 and CCD2 40. Highest sampled GPU average power 22 W. Short samples cannot establish load power. Direct throttling status unavailable.

Next use `bash run_vk_verify.sh --radeon-burst` once after saving work. Same shader and nonce ranges. Check the warmup immediately, then save each of nine sequential batches and check all flags after the burst. A mismatch during the burst will only be detected after all nine finish. Temperature checks remain between submissions. Wall time includes sensor checks, clearing buffers, fence handling and flag copies, excluding warmup and deferred CPU verification. Compare submit-to-fence rates separately. Software test `bash run_vk_verify.sh --software-burst` passed 655,360 flags in vk-software-burst-20261213-173637.log with identical hit counts and target. Original software scan also passed.

## December 13 — deferred verification burst

RX 6650 XT RADV NAVI23, vk-radeon-burst-20261213-173759.log. All 655,360 candidate flags matched, including 155 filter hits and one target. Nine timed batches finished 589,824 hashes in 3.040042 ms summed submit-to-fence time (195.12 median, 196.49 peak, 194.02 aggregate MH/s). Wall time excluding warmup and deferred verification was 20.796758 ms (28.36 MH/s). The 17.756716 ms outside submission and waits accounted for 85.4% of wall time. No sustained result. Sampled maxima in C were edge 56, junction 59, memory 58, Tctl 40.375, CCD1 59.25, CCD2 35.75. Highest sampled GPU average power 23 W. Throttle status unavailable.

Repeat `bash run_vk_verify.sh --radeon-burst` with the updated timing breakdown to separate sensor reads, buffer preparation, fence resets and flag copies. Same workload and thermal checks. Software regression vk-software-burst-20261213-173835.log passed every flag and reproduced the hardware hit counts. Software timings cannot attribute the Radeon overhead.

## December 13 — instrumented burst and packed flags

Host vk-radeon-burst-20261213-173903.log, RX 6650 XT RADV NAVI23. All 655,360 flags passed. Nine timed batches completed 589,824 candidates in 20.561 ms wall time (28.69 MH/s). Copying flags took 13.215 ms (64.3%), power reads 2.279 ms, temperature reads 1.788 ms and submission through fence completion 3.022 ms (196.29 median, 202.06 peak, 195.17 aggregate MH/s). Deferred verification excluded. Sampled maxima in C were edge 56, junction 59, memory 58, Tctl 38.25, CCD1 58 and CCD2 32.5. Peak sampled GPU average power 23 W. Direct throttle status and sustained rate unavailable.

New packed mode uses atomic OR for shared 32-bit words. Nine copies total 73,728 bytes instead of 2,359,296. Same ranges, thermal checks and CPU verification. Run `bash run_vk_verify.sh --software-packed` to reproduce vk-software-packed-20261213-173936.log. All flags and per-batch hit counts matched. The unpacked software regression passed too. An isolated copy with FILTER_MASK = 0 forced all 32 bits per word to be set (vk-packed-allhits-20261213.log). Save work before `bash run_vk_verify.sh --radeon-packed`. Compare flag copy time and wall rate against the instrumented burst. Stop on any error.

## December 13 — packed Radeon result

Host `bash run_vk_verify.sh --radeon-packed`, vk-radeon-packed-20261213-174040.log, RX 6650 XT RADV NAVI23. All 655,360 flags matched. Nine batches completed 589,824 timed candidates in 7.308680 ms wall time excluding deferred CPU verification (80.70 MH/s, 2.81 times the previous 28.69). Copy time fell from 13.215 to 0.434 ms. Temperature and power reads took 3.791 ms combined (51.9%). Submit-to-fence median 200.37, peak 205.45, aggregate 197.51 MH/s. No sustained measurement. Sampled maxima in C were edge 56, junction 59, memory 58, Tctl 37.625, CCD1 61 and CCD2 33.25. Highest sampled GPU average power 23 W. Direct throttling status unavailable.

Next compare 262,144 candidates per dispatch with the same packed shader, one warmup, nine timed batches and unchanged temperature checks before and after each dispatch. Software `bash run_vk_verify.sh --software-packed-256k` verified all 2,621,440 flags and genesis in vk-software-packed-256k-20261213-174101.log. Original packed software test also passed. Save work before `bash run_vk_verify.sh --radeon-packed-256k`. Stop on error.

## December 13 — packed 256K Radeon result

Host `bash run_vk_verify.sh --radeon-packed-256k`, vk-radeon-packed-256k-20261213-174209.log. RX 6650 XT (RADV NAVI23) matched 2,621,440 flags with 639 filter hits including genesis. Nine timed batches completed 2,359,296 candidates in 15.054916 ms wall time excluding deferred verification. Wall rate rose from 80.70 to 156.71 MH/s (+94.2%). Submit-to-fence median 311.10, peak 376.21, aggregate 316.94 MH/s over 7.443996 ms. Power and temperature reads took 5.813 ms combined. Sampled maxima in C were edge 56, junction 59, memory 58, Tctl 42.5, CCD1 60 and CCD2 34. Highest sampled GPU average power 23 W. Sustained rate, sustained power and direct throttle status unavailable.

Next compare 1,048,576 candidates per dispatch. `bash run_vk_verify.sh --software-packed-1m` passed 10,485,760 flags and genesis in 13.637 seconds total (vk-software-packed-1m-20261213-174235.log). This mode allows 45 seconds overall for CPU verification. The five-second fence timeout, sensor loss checks and 88 C cutoff remain unchanged. Save work before `bash run_vk_verify.sh --radeon-packed-1m` and stop on error. Physical test pending.

## December 13 — two packed 1M Radeon bursts

Both `bash run_vk_verify.sh --radeon-packed-1m` runs on the RX 6650 XT (RADV NAVI23) matched all 10,485,760 filter decisions with 2,516 hits including genesis. Nine timed batches completed 9,437,184 candidates per run. Rates in MH/s, excluding warmup and deferred CPU verification.

| Log | Dispatch median | Peak | Aggregate | Wall rate | Wall ms | Copy ms |
|---|---:|---:|---:|---:|---:|---:|
| vk-radeon-packed-1m-20261213-174502.log | 550.99 | 619.61 | 494.55 | 302.73 | 31.173 | 7.177 |
| vk-radeon-packed-1m-20261213-174626.log | 457.17 | 564.94 | 440.33 | 282.33 | 33.427 | 6.998 |

Both sampled 56 C edge, 59 C junction, 58 C memory and 25 W peak GPU average power. Across runs Tctl peaked at 53.375 C and hottest CCD at 60.5 C. No direct throttle data or sustained rate. These brief samples cannot establish load power.

Next compare `bash run_vk_verify.sh --radeon-list-1m` after saving work. Same ranges and relaxed filter. Each hit atomically reserves a nonce slot. The host rejects overflow above 1,024 per batch, duplicates, out-of-range hits and differences from scalar verification. Nine result copies total 36,900 bytes versus 1,179,648 packed. Physical test pending. Software `bash run_vk_verify.sh --software-list-1m` passed in vk-software-list-1m-20261213-174735.log with identical per-batch counts and target. An isolated MAX_HITS = 4 software test correctly aborted on overflow.

## December 13 — compact candidate lists on RADV

Host `bash run_vk_verify.sh --radeon-list-1m`, vk-radeon-list-1m-20261213-174838.log. RX 6650 XT RADV NAVI23 passed 10,485,760 decisions with 2,516 filter hits including genesis. Nine timed batches completed 9,437,184 attempts in 28.223 ms wall time excluding deferred verification (334.38 MH/s, 10.5% above the better packed burst). Copy time fell to 0.242 ms for 36,900 bytes. Submit-to-fence median 484.00, peak 524.74 and aggregate 460.15 MH/s. Peak sampled C readings were edge 56, junction 58, memory 56, Tctl 52.5, CCD1 36 and CCD2 60.25. Peak sampled GPU average power 25 W. Direct throttle status and sustained rate unavailable.

Next opt-in test `bash run_vk_verify.sh --radeon-replay-1s`. Save work and stop on error. It precomputes scalar hit sets for three rotating 1,048,576-nonce ranges (274, 247, 264 hits), then submits one batch at a time for one second. Only completed batches with matching counts and sets are counted. Wall time includes list checks and monitoring, excludes scalar setup and includes the last batch through completion. Attempts repeat. No sustained conclusion from one second. Software `bash run_vk_verify.sh --software-replay-1s` passed 12 batches in vk-software-replay-1s-20261213-174932.log.

## December 13 — one-second Radeon replay

Host `bash run_vk_verify.sh --radeon-replay-1s`, vk-radeon-replay-1s-20261213-175045.log. AMD Radeon RX 6650 XT (RADV NAVI23) completed 475 verified batches, 498,073,600 repeated attempts in 1.002936551 s. Wall throughput including checks and monitoring was 496.62 MH/s. Dispatch median 756.80, peak 844.13 and aggregate 714.83 MH/s. Sampled maxima in C were edge 57, junction 62, memory 58, Tctl 62.375, CCD1 64.5 and CCD2 40.75. Highest sampled GPU average power 46 W. Direct throttling unavailable. This short test does not establish sustained performance.

Next run `bash run_vk_verify.sh --radeon-replay-5s` once after saving work. Same shader, three ranges, verification, sensor-loss stop and 88 C cutoff. Window boundaries use the first verified batch completion at or after each second. Rates use actual elapsed time. Software `bash run_vk_verify.sh --software-replay-5s` passed 78 batches across five windows in vk-software-replay-5s-20261213-175115.log. Physical five-second test pending.

## December 13 — first five-second Radeon replay

Host `bash run_vk_verify.sh --radeon-replay-5s`, vk-radeon-replay-5s-20261213-180135.log. RX 6650 XT (RADV NAVI23) completed 2,538 verified batches, 2,661,285,888 repeated attempts in 5.002325444 s, 532.01 MH/s wall including monitoring and checks. Dispatch median 977.16, peak 1,238.50 and aggregate 787.61 MH/s. First recorded dispatch above 1 GH/s. Sustained target remains open.

Window rates were 686.99, 685.47, 585.47, 350.57 and 351.64 MH/s. Final two averaged 351.11 versus 686.23 in the first two, down 48.8%. Peak samples were 91 W GPU average power, 53 C edge, 68 C junction, 50 C memory, 62.5 C Tctl, 64.5 C CCD1 and 46.5 C CCD2. Throttle status unavailable. Cause of slowdown unknown.

Repeat the same five-second command before extending the run. New window diagnostics report aggregate dispatch rate, mean submit-to-fence, sensor and remaining time per batch, peak junction and median sampled power, sclk and GPU busy when available. Optional clock and busy reads approximately every 100 ms contribute to remaining time. Thermal checks unchanged. Software regression vk-software-replay-5s-20261213-180232.log passed 78 batches. Physical diagnostics pending.

## December 13 — instrumented five-second replay

RX 6650 XT RADV NAVI23, `bash run_vk_verify.sh --radeon-replay-5s`, vk-radeon-replay-5s-20261213-180434.log. All 2,436 batches verified (2,554,331,136 repeated attempts in 5.000284175 s). Wall 510.84 MH/s. Dispatch median 881.67, peak 1,171.16, aggregate 829.87 MH/s. Peak sampled GPU average power 74 W. Max C readings were edge 53, junction 66, memory 52, Tctl 59 and both CCDs 60.75.

Window 4 to 5 wall rate fell 523.73 to 416.68 MH/s. Submit-to-fence duration rose 460.2 us per batch while sensors rose 55.5 us. Median clock fell 1719.5 to 1093.5 MHz, median power 53 to 40 W, busy held at 70.5% and peak junction held at 60 C. Clock change coincided with slower dispatches. Cause unresolved, throttle status unavailable.

Next compare `bash run_vk_verify.sh --radeon-power10-5s` after saving work. Same five-second replay with power reads limited to once per 100 ms. Lower sampling frequency can miss power peaks. Temperature checks before and after every dispatch, 88 C stop and loss-of-reading stop unchanged. Software vk-software-power10-5s-20261213-180519.log passed 77 batches. Simulated 1,000 checks spaced 1 ms apart produced 10 power and 1,000 temperature reads. Physical comparison pending.

## December 13 — 10 Hz power sampling

Host `bash run_vk_verify.sh --radeon-power10-5s`, vk-radeon-power10-5s-20261213-180630.log. RX 6650 XT RADV NAVI23 passed 2,173 batches (2,278,555,648 repeated attempts in 5.000257678 s). Wall 455.69 MH/s versus 510.84 previously. Dispatch median 746.48, peak 1,131.47, aggregate 638.16 MH/s. Power reads cost 2.6–9.2 us/batch. Temperature checks cost 520.8–692.6 us/batch. Median clock fell from 1569.5 MHz in window 1 to 980 MHz in window 4 as wall rate fell from 555.55 to 340.69 MH/s. Reduced power sampling did not prevent the decline. Single runs cannot establish causality. Peak samples were 74 W GPU average power, 52 C edge, 64 C junction, 50 C memory, 58.625 C Tctl, 46.5 C CCD1 and 59.75 C CCD2. Direct throttle status unavailable.

Next compare `bash run_vk_verify.sh --radeon-2m-5s` after saving work. Same five seconds and 10 Hz power limit, with 2,097,152 attempts per submission to amortize host checks. Temperature checks remain before and after every batch and in the launcher. Larger batches increase time between dispatch checks. Overall timeout 45 s for scalar setup and replay. Five-second fence deadline unchanged. `bash run_vk_verify.sh --software-2m-5s` passed 38 batches (79,691,776 repeated attempts), reference hit counts 519, 489 and 533, vk-software-2m-5s-20261213-180712.log. Physical comparison pending.

## December 13 — 2M replay exceeds 1 GH/s dispatch aggregate

Host `bash run_vk_verify.sh --radeon-2m-5s`, vk-radeon-2m-5s-20261213-180758.log. RX 6650 XT RADV NAVI23 passed 1,689 batches (3,542,089,728 repeated attempts in 5.001505023 s). Wall rate 708.20 MH/s including verification and monitoring, up 55.4% from the prior 1M power10 trial. Windows ranged from 704.15 to 717.74 MH/s. Submit-to-fence median 1,023.31, peak 1,242.15 and aggregate 1,027.19 MH/s. All five windows exceeded 1 GH/s for dispatch time alone. Sensor reads took about 1.33 s overall. Sustained 1 GH/s wall rate remains open.

Median clock by window ranged from 1,865 to 1,972 MHz. Peak samples were GPU average power 79 W, edge 52 C, junction 65 C, memory 50 C, Tctl 63.25 C, CCD1 63.5 C, CCD2 44.25 C. Throttle flags unavailable.

Next compare `bash run_vk_verify.sh --radeon-4m-5s`. Save work first. Use 65,535 groups of 64 (4,194,240 attempts) and 2,048 candidate slots per batch. Same five seconds, 10 Hz power cap, temperature checks before and after each submission, independent launcher monitor and 88 C stop. Larger batches increase time between checks in Python. Software `bash run_vk_verify.sh --software-4m-5s` passed 20 batches, 83,884,800 repeated attempts, reference hit counts 1004, 1003 and 973 in vk-software-4m-5s-20261213-180841.log. Physical comparison pending.

## December 13 — 4M replay crosses 1 GH/s wall rate in three windows

Host `bash run_vk_verify.sh --radeon-4m-5s`, vk-radeon-4m-5s-20261213-180939.log. RX 6650 XT RADV NAVI23 completed 1,179 verified batches, 4,945,008,960 repeated attempts in 5.002807352 seconds. Wall rate 988.45 MH/s including verification and monitoring. Windows 1029.74, 1048.50, 1033.64, 933.57 and 896.56 MH/s. Dispatch median 1243.98, peak 1314.88 and aggregate 1214.52 MH/s. At the same completed count, reaching 1 GH/s would require saving 57.8 ms overall (49 us/batch). Sustained target remains open.

From window 2 to 5 mean sensor time increased from 434.8 to 778.0 us/batch, dispatch duration rose from 3355.0 to 3608.0 us and median GPU clock fell from 2450.5 to 2305.5 MHz. Peak sampled GPU average power 134 W. Max C readings were edge 56, junction 82, memory 52, Tctl 64.375, CCD1 64.25 and CCD2 37. Direct throttling unavailable. The junction reading was 6 C below the stop threshold. Keep duration and batch size fixed.

Next compare `bash run_vk_verify.sh --radeon-host-4m-5s` once after cooling and saving work. Same GPU shader, ranges and duration. Reuse sensor file handles with fresh offset-zero reads before and after each dispatch. Copy the expected-length nonce list in one read, still checking count and exact membership. The 88 C cutoff, independent launcher monitor and sensor loss stop remain. Software `bash run_vk_verify.sh --software-host-4m-5s` passed 83,884,800 replayed decisions in vk-software-host-4m-5s-20261213-181055.log. Radeon performance pending.

## December 13 — first five-second Radeon wall average above 1 GH/s

Host command `bash run_vk_verify.sh --radeon-host-4m-5s`, log `vk-radeon-host-4m-5s-20261213-181138.log`. AMD Radeon RX 6650 XT (RADV NAVI23) completed 1,297 verified batches of 4,194,240 attempts in 5.000135931 s. Recomputed wall throughput was **1,087.96 MH/s** (5,439,929,280 repeated attempts), 10.1% above the previous 988.45 MH/s trial. Three rotating ranges were replayed. The CPU prepared reference sets before timing and checked each returned list during timing. Monitoring is included. No CPU mining.

| Window | Wall MH/s | Junction max °C |
|---|---:|---:|
| 1 | 1088.36 | 81 |
| 2 | 1065.76 | 82 |
| 3 | 1099.55 | 86 |
| 4 | 1090.10 | 86 |
| 5 | 1096.02 | 87 |

Median window 1,090.10 MH/s. Dispatch-only median 1,243.65, peak 1,320.58 and aggregate 1,245.21 MH/s. Highest sampled GPU average power 139 W. Other maxima in C were edge 57, memory 52, Tctl 62.5, CCD1 63 and CCD2 49.25. Direct throttling unavailable.

The 87 C junction peak was only 1 C below the 88 C stop. Pause further load testing and review thermal headroom before repeating or extending. Five-second target achieved once. Repeatability and longer sustained throughput remain open.

## December 13 — revised software temperature limits

Supersedes the earlier uniform 88 C GPU stop. The Vulkan launcher watchdog and worker share miner_thermal.py with the GPU benchmark temperature checks. Stop at or above 88 C Ryzen Tctl or CCD, 85 C Radeon edge, 95 C junction, or 90 C GPU memory. Edge is more restrictive than before. Missing required channels, lost readings and invalid or nonpositive samples stop the run. The launcher prints the active thresholds at startup. No firmware, driver, fan or power limit changes. Clover remains disabled.

Tested simulated readings just below, at and above each threshold, malformed and missing data, and the five-case software Vulkan regression via `bash run_vk_verify.sh`. No physical Radeon work submitted. The previous 1.088 GH/s result remains a five-second observation.

## December 13 — 15-second confirmation prepared

The next physical check is `bash run_vk_verify.sh --radeon-host-4m-15s` from Miner. Save work first. Same 4,194,240-attempt batches, three rotating scalar-verified ranges and shader as the 1,087.96 MH/s run. Logs use vk-radeon-host-4m-15s-*.log. The launcher locks against another invocation of itself and allows 45 seconds including reference preparation. It checks CPU 88 C, GPU edge 85 C, junction 95 C and memory 90 C. Stop on any error. No automatic repeat.

Progress lines show each window's wall rate and junction maximum. Compare overall wall rate, number of windows at or above 1 GH/s and first versus last five windows. Progress reporting during replay counts toward elapsed time. A PASS indicates correct results independently of speed.

Software `bash run_vk_verify.sh --software-host-4m-15s` passed 60 batches (251,654,400 repeated attempts) in 15.140568288 s, vk-software-host-4m-15s-20261213-184053.log. Tctl peaked at 60.125 C and hottest CCD at 60 C. No power or throttle data. Physical confirmation pending because the sandbox lacks /dev/dri.

## December 13 — repeatable 15-second Radeon wall rate above 1 GH/s

Two separate host runs of `bash run_vk_verify.sh --radeon-host-4m-15s` on AMD Radeon RX 6650 XT (RADV NAVI23) passed all candidate-list checks. All 30 one-second windows exceeded 1 GH/s including monitoring and verification. The three nonce ranges repeat. Counts below are completed attempts, not distinct nonces. Rates are MH/s.

| Log | Attempts | Wall average | Window min / median / peak | Dispatch median / peak / aggregate | Peak sampled GPU W | Junction max C |
|---|---:|---:|---|---|---:|---:|
| vk-radeon-host-4m-15s-20261213-184206.log | 16,038,773,760 | 1069.03 | 1061.14 / 1064.05 / 1095.70 | 1243.42 / 1319.92 / 1241.96 | 140 | 93 |
| vk-radeon-host-4m-15s-20261213-184406.log | 16,172,989,440 | 1078.19 | 1058.13 / 1073.98 / 1120.38 | 1249.05 / 1320.84 / 1248.32 | 142 | 90 |

First to last five-window wall rates were 1067.58 to 1064.75 and 1083.63 to 1075.96. Other maxima across runs in C were edge 63, memory 58, Tctl 61.375 and hottest CCD 62.25. Direct throttle status unavailable. The warmer run came within 2 C of the 95 C stop. These independent runs establish 15-second repeatability only. Before extending duration, prioritize reducing heat at the same target rate, for example via an optional software pacing test. No hardware or thermal settings changed.

## December 13 — paced 15-second efficiency comparison

Save work and let the card cool. Run `bash run_vk_verify.sh --radeon-paced-4m-15s` once in the Miner folder. Keep the unpaced `--radeon-host-4m-15s` as the control. The new mode targets 1,020 MH/s wall (4.112 ms per completed batch including verification and pauses). It sleeps only if ahead and resets the schedule after a slow batch. Same shader, ranges, duration, thermal limits and verification. No hardware controls changed. Stop on any error.

Compare all 15 wall windows, peak junction and sampled power against the two unpaced trials (90–93 C junction, 140–142 W peak sampled power, 135.5 and 137 W medians of window power medians). A lower power reading alone does not establish better energy efficiency. New confirmation runs report mean sampled GPU watts and approximate J/GH from measured wall throughput. These exclude scalar setup, CPU and whole-system power. Direct throttling data unavailable.

Software `bash run_vk_verify.sh --software-paced-4m-15s` passed 61 batches (255,848,640 attempts) in vk-software-paced-4m-15s-20261213-184816.log. Tctl peak 61.125 C, CCD peak 64.75 C. Software was below target and needed no pauses. Separate simulated timing tests covered both prior runs and a delayed batch. A timer-only check exercised 250 actual pauses in 1.028 s with synthetic work. No physical GPU result yet because the sandbox lacks a render device.

## December 13 — paced Radeon comparison and power accounting

Host `bash run_vk_verify.sh --radeon-paced-4m-15s`, vk-radeon-paced-4m-15s-20261213-192937.log. RX 6650 XT RADV NAVI23. 3,634 verified batches, 15,241,868,160 repeated attempts in 15.001994997 s including 1.34286 s of pacing and all in-loop checks. Wall 1,015.99 MH/s. All 15 windows exceeded 1 GH/s (minimum 1,012.39, median 1,015.64, peak 1,019.38 MH/s). First five 1,014.06 and last five 1,017.91 MH/s. Dispatch median 1,241.75, peak 1,315.39, aggregate 1,239.53 MH/s.

GPU power samples averaged 127.93 W (147 readings), estimated 125.92 J/GH excluding CPU and system power. Peak sampled 131 W versus 140–142 W unpaced. Peak junction 91 C versus 90–93 C unpaced. The below-90 C goal was missed. Other maxima in C were memory 58, edge 63, Tctl 64.625, CCD1 64.75 and CCD2 59.25. No direct throttle data. The earlier controls lack measured mean watts, so a J/GH improvement is unproven.

The first paced window omitted four readings from its displayed sample count and median because setup indexing survived a list reset. Overall mean, energy estimate and throughput unaffected. Reset the index with the list, check window totals and print pre-replay junction for future comparisons. Verified with an isolated five-second software run using synthetic power samples and the regular five-case regression. Next compare matched starting temperatures over 15 seconds before increasing duration. No limit changes.

## December 13 — second paced 15-second Radeon pass

Host `bash run_vk_verify.sh --radeon-paced-4m-15s`, vk-radeon-paced-4m-15s-20261213-193221.log, RX 6650 XT RADV NAVI23. 3,638 verified batches, 15,258,645,120 repeated attempts in 15.003052331 s. Wall 1,017.04 MH/s including 1.41185 s of pacing. All 15 windows exceeded 1 GH/s. Window min/median/peak 1,013.49/1,016.82/1,019.14 MH/s, first and last five 1,017.12 and 1,016.27. Dispatch median/peak/aggregate 1,245.39/1,315.32/1,240.89 MH/s.

Junction started at 53 C and peaked at 88 C. Other sampled maxima in C were edge 61, memory 56, Tctl 64.375, CCD1 64.5 and CCD2 63.75. All window counts sum to 146 power samples. Mean 126.53 W, peak 129 W, estimated GPU energy 124.41 J/GH. Direct throttle status unavailable. Both paced runs passed 15/15, but only this one stayed below 90 C. The next comparison needs an unpaced `bash run_vk_verify.sh --radeon-host-4m-15s` with similar starting junction and mean power reporting. Older unpaced logs lack both measurements.

## December 13 — matched 53 C starts, 15-second comparison

Host `bash run_vk_verify.sh --radeon-host-4m-15s`, vk-radeon-host-4m-15s-20261213-193427.log, AMD Radeon RX 6650 XT (RADV NAVI23). Both runs started at 53 C junction and exceeded 1 GH/s wall in all 15 windows. Reference setup excluded. Monitoring, pauses and candidate-list verification included.

| Mode | Wall MH/s | Window min / median / peak MH/s | Mean / peak sampled GPU W | Estimated J/GH | Peak junction C |
|---|---:|---|---|---:|---:|
| Paced 193221 | 1017.04 | 1013.49 / 1016.82 / 1019.14 | 126.53 / 129 | 124.41 | 88 |
| Unpaced 193427 | 1083.18 | 1073.53 / 1082.20 / 1090.29 | 135.73 / 141 | 125.31 | 93 |

The unpaced run completed 3,874 verified batches, 16,248,485,760 repeated attempts in 15.000672184 s. First and last five windows 1082.60 and 1081.86 MH/s. Dispatch median 1244.88, peak 1320.74 and aggregate 1248.43 MH/s. Sampled maxima in C were memory 56, edge 62, Tctl 65.125, CCD1 65 and CCD2 63.75. Direct throttle status unavailable. Checked batch sums and power sample counts (146 paced, 148 unpaced) against both logs.

Pacing reduced mean sampled GPU power by 9.20 W (6.8%) and peak junction by 5 C in this pair. The estimated 0.7% energy-per-hash difference is too small to establish a repeatable advantage from one pair. Select pacing for the next test based on temperature margin while meeting throughput. Avoid extending unpaced runs given the 93 C peak and 95 C stop.

## December 13 — paced 30-second mode prepared

Save work, let the junction cool toward 53 C and run `bash run_vk_verify.sh --radeon-paced-4m-30s` once. Same 1,020 MH/s target, three rotating ranges, shader and sensor stops. The launcher allows 65 seconds including scalar setup. The fence timeout stays at five seconds. Stop on any error or thermal cutoff. Physical test pending. Compare minimum, median and overall wall rates, final five windows and junction trend.

Software `bash run_vk_verify.sh --software-paced-4m-30s` passed 120 batches, 503,308,800 repeated attempts in 30.247427849 s (vk-software-paced-4m-30s-20261213-193559.log). Software stayed below the pacing target, so it did not exercise sleep. Tctl peaked at 66.5 C and hottest CCD at 67.5 C. Power and throttle data unavailable.

## December 13 — launcher diagnostics

No physical 30-second log appeared after the reported silent attempt. The launcher lock was free. Invalid or extra arguments previously exited silently before logging, but the exact cause is unknown. Added startup and error messages and a shortcut `bash run30.sh` for the paced Radeon test. Verified option forwarding and logging with an isolated mock worker, invalid argument diagnostics, and the software five-case regression. No GPU work submitted during debugging.

## December 13 — first 30-second paced Radeon confirmation

Host `bash run30.sh`, vk-radeon-paced-4m-30s-20261213-200108.log. AMD Radeon RX 6650 XT (RADV NAVI23), three repeated ranges. Summing the 30 windows gives 7,268 verified batches of 4,194,240 attempts, 30,483,736,320 total in 30.001696265 s. Wall throughput **1,016.07 MH/s** including monitoring, verification and 2.565 s of pacing. All 30 windows exceeded 1 GH/s. Wall min/median/peak 1,010.97/1,016.89/1,018.96 MH/s. First five windows averaged 1,016.64 and last five 1,017.05. Dispatch median/peak/aggregate 1,241.32/1,319.37/1,238.83 MH/s.

| Windows | Wall MH/s | Peak junction C |
|---|---:|---:|
| 1–10 | 1017.00 | 86 |
| 11–20 | 1014.78 | 88 |
| 21–30 | 1016.43 | 90 |

Junction started at 51 C and reached 90 C during the final four windows, 5 C below the 95 C stop. Thermal equilibrium is unconfirmed. Other sampled maxima in C were edge 62, memory 58, Tctl 67.75, CCD1 68.5 and CCD2 63.25. Power sample count verified at 293, mean 127.42 W and peak 130 W. Estimated GPU-only 125.40 J/GH. Direct throttle status unavailable.

## December 13 — 60-second paced confirmation prepared

After cooling toward the 51 C start and saving work, run `bash run60.sh` once. Same 1,020 MH/s pacing target, shader, ranges, batch size, checks and limits. The wrapper selects `--radeon-paced-4m-60s` with a 95-second overall timeout including scalar setup. The five-second fence timeout is unchanged. Compare six ten-window blocks for thermal drift. Stop on error or cutoff. Physical test pending.

Software `bash run_vk_verify.sh --software-paced-4m-60s` passed 238 batches (998,229,120 repeated attempts in 60.190028213 s), vk-software-paced-4m-60s-20261213-200454.log. Tctl reached 66.25 C, hottest CCD 71 C. No software pacing pauses, GPU power or throttle data. Verified run60.sh option forwarding separately with a mock worker.

## December 13 — first successful 60-second Radeon confirmation

Host `bash run60.sh`, log `vk-radeon-paced-4m-60s-20261213-200651.log`. AMD Radeon RX 6650 XT (RADV NAVI23) sustained **1,016.41 MH/s wall over 60.004068594 s**. Verified the sum of 14,541 completed batches of 4,194,240 attempts against the log. All 60,988,443,840 attempts replayed three rotating nonce ranges. The CPU checked every returned candidate list against scalar reference sets prepared before timing. Wall time includes monitoring, verification and 5.28531 s of pacing.

All 60 windows exceeded 1 GH/s. Wall min/median/peak 1,011.05/1,016.93/1,019.86 MH/s. First five averaged 1,015.22 and last five 1,018.64 MH/s. Dispatch-only median/peak/aggregate 1,242.20/1,320.86/1,239.26 MH/s.

| Windows | Wall MH/s | Peak junction C |
|---|---:|---:|
| 1–10 | 1016.30 | 90 |
| 11–20 | 1015.16 | 91 |
| 21–30 | 1017.88 | 92 |
| 31–40 | 1016.20 | 93 |
| 41–50 | 1015.95 | 93 |
| 51–60 | 1016.95 | 94 |

Verified 586 GPU power samples. Reported mean 129.05 W, peak 132 W and estimated GPU energy 126.96 J/GH. Direct throttle status unavailable. Sampled maxima in C were memory 62, edge 66, Tctl 65.875, CCD1 67.5 and CCD2 66. Junction started at 55 C and reached 94 C in windows 54 and 57–60, only 1 C below the 95 C software cutoff. Thermal equilibrium and repeatability at 60 seconds remain unconfirmed. Pause further load tests. Next review cooling and fan telemetry before extending duration or adding CPU load. No settings changed.

## December 13 — combined CPU and Vulkan pilot

First physical test pending. Save work, let the GPU cool to the prior 51–55 C starting range and run `bash run_combined.sh` once from Miner. Equivalent to `bash run_vk_verify.sh --radeon-combined-5s`. The pilot runs for five seconds after setup. No separate miner should be running. The previous minute-long GPU-only run reached 94 C. Keep CPU and CCD 88 C, GPU edge 85 C, junction 95 C and memory 90 C stops and stop on sensor loss. Do not retry a cutoff.

Four CPU threads run the early-scheduled SHA-NI pair assembly via a temporary shared library compiled by g++ during setup. Each repeats a separate 131,072-nonce interval within 0–524,287, scalar-checked before timing for zero full target matches. Startup checks cover both genesis lanes and resume. The original benchmark retains its genesis-centered start. The paced Vulkan worker keeps three separate 4,194,240-attempt ranges beginning at genesis minus 2,097,120. Overlap and wrap inputs are rejected. All results are repeated attempts, not unique nonces. The launcher samples temperatures throughout and the Vulkan thread checks each dispatch.

Use the Shared timer and Combined lines. CPU chunks completed after the last verified Vulkan batch are excluded. Combined windows use the same boundaries as Vulkan. Remaining replay statistics and GPU power estimates are Vulkan-only. CPU package power, whole-system power and throttle flags unavailable.

Built v2 variants via `bash build_v2.sh "$(mktemp -d)"` to preserve archived results. Two `bash run_vk_verify.sh --software-combined-5s` coordination checks passed (vk-software-combined-5s-20261213-201136.log and 201211.log). The final run counted 763,625,472 SHA-NI and 79,690,560 llvmpipe attempts in 5.250341020 s, 160.62 MH/s combined, Tctl and hottest CCD 67 C. Both paths used CPU hardware. No Radeon performance inferred. Real GPU inaccessible in this sandbox.

## December 13 — first simultaneous Ryzen and Radeon result

Host `bash run_combined.sh`, vk-radeon-combined-5s-20261213-201318.log. Four Ryzen 9 5900X SHA-NI workers completed 732,168,192 attempts (146.36 MH/s) while the RX 6650 XT (RADV NAVI23) completed 1,212 verified batches of 4,194,240 (5,083,418,880 attempts, 1,016.14 MH/s). Recomputed total 5,815,587,072 repeated attempts on disjoint ranges in 5.002674565 s, **1,162.50 MH/s combined**. Combined window minimum/median/peak 1,158.44/1,163.80/1,164.85 MH/s. GPU alone exceeded 1 GH/s in all five windows. Longer combined operation untested.

Junction started at 56 C and peaked at 87 C. Edge 61 C, memory 56 C, Tctl 66.25 C and hottest CCD 67 C. GPU power averaged 124.71 W over 49 readings and peaked at 129 W. The logged 122.73 J/GH applies to the GPU only. CPU package power, system power and direct throttle status unavailable.

Next compare `bash run_combined.sh 8` once after cooling. Same paced GPU settings and five-second timer. Eight CPU intervals cover 0–1,048,575. Default remains four. Software-only coordination via `bash run_vk_verify.sh --software-combined8-5s` passed 1,489,633,280 SHA-NI and 79,690,560 llvmpipe attempts. Tctl 71 C and hottest CCD 71.75 C. No physical eight-worker Radeon result yet.

Software test log vk-software-combined8-5s-20261213-201413.log.

## December 13 — eight CPU workers with the Radeon

Host `bash run_combined.sh 8`, vk-radeon-combined8-5s-20261213-201828.log. Ryzen 9 5900X SHA-NI workers completed 1,438,515,200 attempts (287.69 MH/s) and RX 6650 XT RADV NAVI23 completed 1,210 verified batches (5,075,030,400 attempts, 1,014.95 MH/s). Recomputed 6,513,545,600 repeated attempts in 5.000291169 s, **1,302.63 MH/s combined**. Combined window min/median/peak 1,297.31/1,304.55/1,305.02 MH/s. Versus four workers, CPU rate rose 96.6%, Radeon rate fell 0.12% and combined rate rose 12.1%. Both started at 56 C junction. One short trial each.

Peak sampled C readings were junction 88, edge 62, memory 56, Tctl 68.125 and both CCDs 69.5. GPU mean 124.37 W over 49 readings, peak 129 W. CPU package power, whole-system power and direct throttle data unavailable.

Next compare `bash run_combined.sh 12` after cooling. Same five seconds and paced GPU settings. CPU ranges cover 0–1,572,863. Software check `bash run_vk_verify.sh --software-combined12-5s` passed in vk-software-combined12-5s-20261213-201925.log. All 12 workers contributed, with two slower workers while llvmpipe also used the CPU. Tctl 77.875 C, hottest CCD 78.75 C. Physical 12-worker result pending.

## December 13 — twelve CPU workers with the Radeon

Host `bash run_combined.sh 12`, vk-radeon-combined12-5s-20261213-202949.log. The Ryzen 9 5900X completed 2,112,225,280 attempts (422.24 MH/s) alongside 1,210 RX 6650 XT RADV NAVI23 batches (5,075,030,400 attempts, 1,014.51 MH/s). Recomputed total 7,187,255,680 repeated attempts in 5.002453625 s, **1,436.75 MH/s combined**. Combined window min/median/peak 1,432.10/1,436.58/1,440.49 MH/s. Combined rate rose 10.3% from eight workers. Both trials completed the same number of GPU batches.

Junction started at 58 C and peaked at 90 C. Sampled maxima in C were edge 63, memory 58, Tctl 74 and hottest CCD 78. GPU mean 125.69 W (49 samples), peak 130 W. CPU package power, total power and throttle status unavailable. This was a five-second trial only.

Next compare `bash run_combined.sh 16` once after cooling. Same five seconds, automatic scheduling and paced GPU settings. CPU ranges cover 0–2,097,151. Sixteen workers exceed the physical core count. Software `bash run_vk_verify.sh --software-combined16-5s` passed with 2,214,592,512 SHA-NI attempts and 46,136,640 llvmpipe attempts in vk-software-combined16-5s-20261213-203100.log. Tctl 80.625 C, hottest CCD 81.5 C. Both paths used the CPU. Physical Radeon comparison pending. Stop on any error or thermal cutoff.

## December 13 — all 24 logical CPUs enabled

Skip the physical 16-worker trial per Keith. Use `bash run_combined.sh 24` after cooling. This selects 24 SHA-NI workers with automatic scheduling on the 12-core, 24-thread Ryzen 9 5900X. CPU ranges cover 0–3,145,727. Same five-second timer, paced Vulkan ranges, verification, overlap lock and sensor stops. Compare shared-timer rates with the 12-worker 1,436.75 MH/s pilot. The Vulkan host and monitoring threads now share CPU time with 24 workers.

Software `bash run_vk_verify.sh --software-combined24-5s` passed in vk-software-combined24-5s-20261213-203624.log. All 24 workers contributed 2,516,058,112 completed SHA-NI attempts (464.86 MH/s) alongside 41,942,400 software Vulkan attempts over 5.412464783 s. Tctl peaked at 81.125 C and both CCDs at 81.5 C. Power and throttle data unavailable. Physical Radeon comparison pending. Stop on thermal cutoff or error.

## December 13 — all 24 workers reduced combined throughput

Host `bash run_combined.sh 24`, vk-radeon-combined24-5s-20261213-203713.log. Ryzen 9 5900X completed 2,431,123,456 attempts (485.70 MH/s) alongside 1,080 RX 6650 XT RADV NAVI23 batches (4,529,779,200 attempts, 904.98 MH/s). Recomputed 6,960,902,656 repeated attempts in 5.005374494 s, **1,390.69 MH/s combined**. Combined window min/median/peak 1,388.98/1,391.37/1,392.01 MH/s. Compared with 12 workers, CPU gained 63.46 MH/s, GPU lost 109.53 and combined fell 3.2%. The 12-worker pilot remains fastest. GPU dispatch aggregate also fell from 1,244.81 to 1,147.02 MH/s. CPU contention is plausible but unconfirmed.

Junction started at 50 C and peaked at 76 C. Edge 54 C, memory 50 C, Tctl 79.875 C and hottest CCD 81.5 C. GPU mean 100.64 W over 50 samples, peak 110 W. CPU package power, whole-system power and direct throttle status unavailable.

Next compare `bash run_combined.sh 23` after cooling. One fewer CPU worker, automatic scheduling without dedicated affinity. Same five-second settings. Added requested versus elapsed pacing time. Software `bash run_vk_verify.sh --software-combined23-5s` passed with 2,471,231,488 SHA-NI and 46,136,640 llvmpipe attempts (vk-software-combined23-5s-20261213-203818.log). Tctl 81.25 C, hottest CCD 82 C. Simulated clock test verified pacing accounting. Physical Radeon comparison pending.

## December 13 — 23 automatic workers and a reserved-core experiment

Host `bash run_combined.sh 23`, vk-radeon-combined23-5s-20261213-203951.log. Ryzen 9 5900X completed 2,408,054,784 attempts (481.59 MH/s) with 1,054 verified RX 6650 XT RADV NAVI23 batches (4,420,728,960 attempts, 884.11 MH/s). Recomputed total 6,828,783,744 attempts in 5.000195067 s, 1,365.70 MH/s. Combined window min/median/peak 1,340.78/1,355.54/1,400.12 MH/s. The 12-worker result remains best at 1,436.75 MH/s. Pauses exceeded requested time by 230.51 ms. This is consistent with scheduling delays but does not establish the cause.

GPU junction started at 54 C and peaked at 82 C. Other maxima in C were edge 57, memory 54, Tctl 79.25 and hottest CCD 80.75. GPU mean 99.24 W (49 samples), peak 120 W. CPU package power, system power and throttle status unavailable.

Next `bash run_combined.sh 22` uses temporary per-thread affinity. The Vulkan submission thread can run on logical CPUs 11 and 23, which share a physical core. SHA-NI workers each get one of the remaining logical CPUs. This does not exclude OS or driver threads. Other worker counts retain automatic scheduling. Both count and placement change. The five-second workload and thermal limits are unchanged. Software `bash run_vk_verify.sh --software-combined22-5s` passed in vk-software-combined22-5s-20261213-204047.log. Tctl peaked at 80.125 C and hottest CCD at 81.5 C. Physical result pending.

## December 13 — reserved core restores Radeon throughput

Host `bash run_combined.sh 22`, vk-radeon-combined22-5s-20261213-204343.log. Ryzen 9 5900X completed 2,269,773,824 attempts (453.79 MH/s) alongside RX 6650 XT RADV NAVI23 with 1,204 verified batches (5,049,864,960 attempts, 1,009.61 MH/s). Recomputed 7,319,638,784 repeated attempts in 5.001776249 s, **1,463.41 MH/s combined**, best five-second result. Combined window min/median/peak 1,457.09/1,461.43/1,469.94 MH/s. Excess pause time fell from 230.51 ms at 23 automatic workers to 75.67 ms. Both placement and worker count changed.

Junction started at 56 C and peaked at 87 C. Edge 61 C, memory 56 C, Tctl 78.625 C and hottest CCD 80.75 C. GPU mean 123.10 W over 50 samples, peak 129 W. CPU package power, total power and direct throttle status unavailable.

At this CPU rate the Radeon needs 1,046.21 MH/s to reach 1,500 combined. Next compare `bash run_combined.sh 22 1070` after cooling. Same five seconds and affinity, only the Vulkan pacing target changes from 1,020 to 1,070 MH/s. No hardware settings changed. Software vk-software-combined22-1070-5s-20261213-204451.log passed with 2,285,502,464 CPU and 67,107,840 llvmpipe attempts. Tctl 80.375 C, hottest CCD 81.25 C. Software was below the pacing target. A synthetic clock test exercised 1,000 pauses at the new target. Physical run pending.

## December 13 — reserved core at 1,070 MH/s pacing target

Host `bash run_combined.sh 22 1070`, vk-radeon-combined22-1070-5s-20261213-204704.log. Ryzen 9 5900X completed 2,252,996,608 attempts (450.55 MH/s) alongside 1,225 verified RX 6650 XT RADV NAVI23 batches (5,137,944,000 attempts, 1,027.47 MH/s). Recomputed from the shared timer, 7,390,940,608 repeated attempts in 5.000600664 s gave **1,478.01 MH/s combined**, up 14.60 MH/s from the previous five-second trial. Combined window min/median/peak 1,467.42/1,479.24/1,489.00 MH/s. Total pause time 145.68 ms, including 41.84 ms beyond requested sleep.

Junction started at 55 C and peaked at 88 C. Edge 60 C, memory 54 C, Tctl 79.25 C, hottest CCD 80.75 C. GPU mean 124.30 W over 50 readings, peak 133 W. CPU package power, system power and direct throttle status unavailable.

At unchanged CPU throughput, the Radeon needs 1,049.45 MH/s to reach 1,500 combined. Next compare `bash run_combined.sh 22 unpaced` once after cooling. Same five seconds, placement, verification and thermal stops. Only voluntary pacing sleeps removed. Do not extend this test or retry a thermal stop. Software vk-software-combined22-unpaced-5s-20261213-204920.log passed with 2,344,615,936 SHA-NI and 67,107,840 llvmpipe attempts. Tctl 79.5 C and hottest CCD 80.25 C. Physical result pending.

### December 13, 2026 — Combined replay clears 1.5 GH/s

Host `bash run_combined.sh 22 unpaced`, vk-radeon-combined22-unpaced-5s-20261213-205624.log. PASS. With CPUs 11 and 23 reserved for Vulkan submission, 22 Ryzen 9 5900X SHA-NI workers completed 2,269,118,464 attempts (453.59 MH/s). The RX 6650 XT (RADV NAVI23) completed 1,290 verified batches of 4,194,240 (5,410,569,600 attempts, 1,081.56 MH/s). Summing worker and window counts over the shared 5.002575639 s gives **1,535.15 MH/s combined** across 7,679,688,064 repeated attempts on disjoint CPU and GPU ranges. Combined one-second minimum, median and peak were 1,528.41, 1,535.02 and 1,540.07 MH/s. All five cleared 1,500. The gain over the 1070 trial was 57.14 MH/s (3.87%), including 54.09 MH/s from Vulkan.

Junction started at 54 C and reached 84, 87, 88, 89 and 90 C in successive windows. Peak edge 60 C, memory 56 C, Tctl 78.875 C and hottest CCD 80.5 C. GPU power averaged 132.70 W across 50 samples and peaked at 140 W. CPU package power, system power and direct throttle status unavailable. Confirm repeatability with the same five-second command after cooling near 54 C. Keep existing stops and duration. Sustained combined performance remains untested.

### December 13, 2026 — Five-second combined confirmation

`bash run_combined.sh 22 unpaced` passed again (vk-radeon-combined22-unpaced-5s-20261213-205950.log). Ryzen 9 5900X workers completed 2,260,205,568 attempts (452.00 MH/s). RX 6650 XT RADV NAVI23 completed 1,274 verified batches totaling 5,343,461,760 attempts (1,068.60 MH/s). Combined 7,603,667,328 replay attempts in 5.000440536 s gave **1,520.60 MH/s**. One-second combined minimum, median and peak were 1,508.69, 1,517.50 and 1,532.31 MH/s. Recomputed both trials from worker counts, batch counts and shared timers. Across two separate starts the pooled rate was 1,527.87 MH/s and all ten windows exceeded 1,500 MH/s.

Junction rose from 56 to 91 C, leaving 4 C to the configured stop. Peak edge 61 C, memory 56 C, Tctl 79.375 C and hottest CCD 80.75 C. GPU mean 129.54 W across 50 samples, peak 139 W. CPU package power, system power and throttle status unavailable. Before extending duration, test temperature-aware pacing with existing stops and verification intact.

### December 13, 2026 — CPU-only check after reported BIOS tuning

Keith reported completing the BIOS step (proposed all-core negative 5). Firmware values were not independently verified. Reused the December 10 v2 binaries and confirmation order with the previous winner fixed. Both historical summary copies matched. Logs in v2/results-20261213-212736.zip. To reproduce this subset from the project root without changing source files, first check k10temp and ensure no other benchmark is running.

```bash
sed "/^        cases =/,/^        _, best, placement =/c\\        best, placement = 'early', 'auto-23'" v2/bench_v2.py | (cd v2 && python3 -)
```

All 60 scans returned nonce 2083236893. Early auto-23 median 466.505 MH/s, peak 478.21, previous confirmation median 466.41. Baseline auto-24 median 465.90, peak 477.73, previous median 448.025. Each had 30 short scans. No controlled same-session stock comparison or sustained rate. Peak Tctl 75.125 C, CCD1 80.75 C, CCD2 77.5 C. Stop at 88 C or lost readings retained. No machine-check errors seen in current boot journal. Package power and throttle status unavailable. Check light-load and per-core stability before further tuning.

### December 16, 2026 — Individual core check

Keith reported seeing negative 25 in BIOS. The applied Curve Optimizer value is unknown. Do not label either December run as a confirmed -5 or -25 result. No settings changed during this check.

Run `python3 check_cores.py` from the project root. Logs in cores-20261216-204349. One thread per physical core in alternating CCD order, three v2/early scans each with half-second gaps between cores. All 36 returned the expected genesis nonce. Per-core medians ranged from 37.59 to 40.04 MH/s. Sampled Tctl peaked at 59.625 C, CCD1 at 62.5 C and CCD2 at 60.25 C. The runner stops at 88 C or lost sensor data. Package power and throttling unavailable. This short screen does not establish long-term stability.

### December 16 — Three additional per-core passes

Keith believes Curve Optimizer remains at negative 25. This is unverified. No settings changed. Ran `python3 check_cores.py` three times sequentially. Logs in cores-20261216-204518, cores-20261216-204535 and cores-20261216-204552. All 108 scans passed across 12 physical cores, nine per core. Maximum Tctl 60.625 C, CCD1 66.25 C, CCD2 61.5 C. Package power and throttle status unavailable. These short repeated loads leave sustained all-core and prolonged idle stability untested.

### December 16 — Ryzen 9 5900X sustained CPU-only replay

Run `python3 cpu_sustained.py` from the project directory with other benchmarks idle. The runner uses the existing v2/early binary and automatic placement across 24 logical CPUs. It repeats 20 groups of three 240-million-attempt genesis scans. Each group must exit successfully with the expected nonce in every scan. Wall time includes process launches, verification, logging and sensor checks. The script samples k10temp roughly every 100 ms and stops at 88 C or on lost readings. Simulated 88 C, unreadable numeric data and missing file checks passed.

Logs in cpu-sustained-20261216-210014. All 60 scans passed, totaling 14,400,000,000 repeated attempts in 30.672975841 seconds. **469.47 MH/s sustained**, 471.83 MH/s median scan and 489.13 MH/s peak. Zero scans exceeded 500 MH/s. Closing the gap requires about 6.5% more wall throughput. Peak Tctl 70.625 C, CCD1 78.25 C and CCD2 75.25 C. Package power and throttling unavailable. Curve Optimizer possibly negative 25, unconfirmed. This run provides a comparison point for software changes and leaves long-term stability open.
