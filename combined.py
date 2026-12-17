"""Coordinate disjoint SHA-NI ranges with a timed Vulkan replay."""
from bisect import bisect_right
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
import ctypes as C
from pathlib import Path
import os
import subprocess
import tempfile
import threading
import time

from gpu_bench import TARGET, reference

CHUNK = 1 << 17


def cpu_kernel():
    # Load from private executable Linux storage even on noexec NTFS mounts.
    with tempfile.TemporaryDirectory() as folder:
        lib = Path(folder) / 'cpu.so'
        root = Path(__file__).resolve().parent
        subprocess.run(['g++', '-O3', '-std=c++20', '-pthread', '-fPIC', '-shared',
                        '-DMINER_ASM', '-DEARLY_SCHEDULE', '-DMINER_COMBINED',
                        'miner.cpp', 'sha_pair.S', '-o', str(lib)], cwd=root, check=True)
        kernel = C.CDLL(str(lib))  # Releases the GIL during each native call.
    kernel.check_cpu_kernel.argtypes = []
    kernel.scan_cpu_chunk.argtypes = [C.c_uint32, C.c_uint32]
    if kernel.check_cpu_kernel() != 1:
        raise RuntimeError('SHA-NI or CPU lane self-test unavailable')
    return kernel


class CPUReplay:
    def __init__(self, starts, gpu_count, check, workers=4):
        if workers not in (4, 8, 12, 16, 22, 23, 24):
            raise ValueError("Expected 4, 8, 12, 16, 22, 23 or 24 CPU workers")
        self.workers = workers
        self.pins = []
        if workers == 22:
            self.original = os.sched_getaffinity(0)
            topology = Path('/sys/devices/system/cpu')
            siblings = topology / f'cpu{max(self.original)}/topology/thread_siblings_list'
            self.host = set(map(int, siblings.read_text().strip().split(',')))
            if len(self.original) != 24 or len(self.host) != 2 or not self.host <= self.original:
                raise RuntimeError('Expected 24 logical CPUs and an accessible SMT pair')
            self.pins = sorted(self.original - self.host)
            print('Vulkan submission thread CPUs:', sorted(self.host), 'SHA-NI CPUs:', self.pins)
        end = workers * CHUNK
        if any(s < end or s + gpu_count > 2**32 for s in starts):
            raise ValueError('Overlapping or wrapping replay ranges')
        print(f'Checking CPU nonces 0..{end-1} and both SHA-NI lanes', flush=True)
        self.kernel = cpu_kernel()
        for start in range(0, end, CHUNK):
            check()
            if any(int.from_bytes(reference(n),'little') <= TARGET
                   for n in range(start, start+CHUNK)):
                raise RuntimeError('CPU reference range unexpectedly contains a target')
        check()
        self.stop = threading.Event()
        self.go = threading.Event()
        self.done = [[] for _ in range(self.workers)]

    def worker(self, i):
        if self.pins:
            try:
                os.sched_setaffinity(0, {self.pins[i]})
            except OSError:
                self.stop.set()
                raise
        self.go.wait()
        while not self.stop.is_set():
            if self.kernel.scan_cpu_chunk(i*CHUNK, CHUNK) != 0:
                self.stop.set()
                raise RuntimeError(f'CPU worker {i} returned an unexpected target or error')
            self.done[i].append(time.perf_counter_ns())

    @contextmanager
    def running(self):
        with ThreadPoolExecutor(max_workers=self.workers) as pool:
            tasks = []
            try:
                for i in range(self.workers):
                    tasks.append(pool.submit(self.worker, i))
                if self.pins:
                    os.sched_setaffinity(0, self.host)
                yield
            finally:
                self.stop.set()
                self.go.set()
                if self.pins:
                    os.sched_setaffinity(0, self.original)
                for task in tasks:
                    task.result()

    def report(self, begin, wall, gpu_count, hardware, windows, batch_size):
        # Exclude chunks in flight when the last verified Vulkan batch finished.
        counts = [CHUNK*sum(begin <= t <= begin+wall for t in times) for times in self.done]
        if not all(counts):
            raise RuntimeError('Missing completed CPU work')
        cpu = sum(counts)
        label = 'Radeon' if hardware else 'software Vulkan (CPU only)'
        print('SHA-NI completed per worker:', counts)
        print(f'Shared timer {wall} ns: SHA-NI {cpu*1000/wall:.2f} MH/s, '
              f'{label} {gpu_count*1000/wall:.2f} MH/s')
        print(f'Combined: {cpu+gpu_count} completed attempts, {(cpu+gpu_count)*1000/wall:.2f} MH/s')
        boundary = begin
        previous = 0
        for index, (duration, times, *_) in enumerate(windows, 1):
            boundary += duration
            completed = CHUNK * sum(bisect_right(t, boundary) for t in self.done)
            rate = (completed-previous + len(times)*batch_size)*1000/duration
            print(f'Combined window {index}: {rate:.2f} MH/s')
            previous = completed
        if previous != cpu or boundary != begin + wall:
            raise RuntimeError('Incomplete CPU accounting')
        print('CPU package and whole-system power unavailable.')
        return cpu
