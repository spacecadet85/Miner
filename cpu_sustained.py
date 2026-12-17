"""Measure 60 verified v2 early scans on all 24 logical CPUs."""
import csv
import datetime
import fcntl
import hashlib
import re
import shutil
import statistics
import subprocess
import tempfile
import time
from pathlib import Path

from v2.bench_v2 import cpu_order, temperature_paths

ROOT = Path(__file__).resolve().parent
ATTEMPTS = 240_000_000  # miner.cpp benchmark(), workers > 1
GROUPS = 20


def read_temps(paths):
    values = {key: int(path.read_text()) / 1000 for key, path in paths.items()}
    for key, value in values.items():
        if not 0 < value < 88:
            raise RuntimeError(f'STOP {key} {value} C')
    return values


def parse_scans(output):
    lines = output.splitlines()
    if len(lines) != 4 or lines[0] != 'Placement automatic':
        raise RuntimeError('Unexpected benchmark output')
    rates = []
    for line in lines[1:]:
        match = re.fullmatch(r'nonce 2083236893 assembly\s+24 workers [0-9.]+ s ([0-9.]+) MH/s', line)
        if not match:
            raise RuntimeError(f'Invalid scan {line}')
        rates.append(float(match[1]))
    return rates


def run(tmp, folder, raw, temps, summary):
    cpus, cores = cpu_order()
    paths = temperature_paths()
    if len(cpus) != 24 or len(cores) != 12 or not {'Tctl','Tccd1','Tccd2'} <= paths.keys():
        raise RuntimeError('Expected 12 cores, 24 CPUs and all three k10temp readings')
    binary = Path(tmp) / 'early'
    shutil.copyfile(ROOT / 'v2/early', binary)
    binary.chmod(0o700)

    def report(message):
        print(message, flush=True)
        print(message, file=summary, flush=True)

    report(f'24 workers, automatic scheduling, 88 C stop. Logs in {folder}')
    report(f'v2/early SHA256 {hashlib.sha256(binary.read_bytes()).hexdigest()}')
    writer = csv.writer(temps)
    writer.writerow(['monotonic_ns', *paths])
    peaks = dict.fromkeys(paths, 0)

    def sample():
        readings = read_temps(paths)
        writer.writerow([time.monotonic_ns(), *readings.values()])
        temps.flush()
        for key, value in readings.items():
            peaks[key] = max(peaks[key], value)

    sample()
    rates = []
    start = time.monotonic_ns()
    for group in range(1, GROUPS + 1):
        with subprocess.Popen([str(binary), '24'], stdout=subprocess.PIPE,
                              stderr=subprocess.STDOUT, text=True) as proc:
            try:
                deadline = time.monotonic() + 15
                while True:
                    sample()
                    if time.monotonic() >= deadline:
                        raise RuntimeError('Scan timeout')
                    try:
                        output, _ = proc.communicate(timeout=.1)
                        break
                    except subprocess.TimeoutExpired:
                        continue
            finally:
                if proc.poll() is None:
                    proc.kill()
        sample()
        print(output, file=raw, flush=True)
        if proc.returncode:
            raise RuntimeError(f'Benchmark exited with {proc.returncode}')
        rates.extend(parse_scans(output))
        elapsed = time.monotonic_ns() - start
        count = len(rates) * ATTEMPTS
        wall = count * 1000 / elapsed
        report(f'{group}/{GROUPS} cumulative {wall:.2f} MH/s, hottest so far {max(peaks.values())} C')
    report(f'PASS {count} repeated attempts in {elapsed} ns, sustained wall {wall:.2f} MH/s')
    report(f'Scan median {statistics.median(rates):.2f}, peak {max(rates):.2f} MH/s, '
           f'{sum(r > 500 for r in rates)}/{len(rates)} above 500 MH/s')
    report(f'Peak C {peaks}. Package power and throttle status unavailable.')


if __name__ == '__main__':
    with (ROOT/'cpu_sustained.py').open() as lock, tempfile.TemporaryDirectory() as tmp:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        folder = ROOT / datetime.datetime.now().strftime('cpu-sustained-%Y%m%d-%H%M%S')
        folder.mkdir()
        with (folder/'raw.txt').open('w') as raw, (folder/'temps.csv').open('w') as temps, (folder/'summary.txt').open('w') as summary:
            try:
                run(tmp, folder, raw, temps, summary)
            except BaseException as error:
                print('STOP', repr(error), file=summary)
                raise
