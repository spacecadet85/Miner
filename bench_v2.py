#!/usr/bin/env python3
import csv
import datetime
import itertools
import os
from pathlib import Path
import random
import re
import shutil
import statistics
import subprocess
import tempfile
import time

base = Path(__file__).resolve().parent
cpu_root = Path('/sys/devices/system/cpu')
variants = ('baseline', 'aligned', 'early')


def number(path):
    try:
        return int(path.read_text())
    except (OSError, ValueError):
        return None


def cpu_order():
    # Alternate L3 groups, filling one thread per core before SMT siblings.
    groups = {}
    for cpu in sorted(os.sched_getaffinity(0)):
        path = cpu_root / f'cpu{cpu}'
        cache = (path / 'cache/index3/shared_cpu_list').read_text().strip()
        core = (path / 'topology/thread_siblings_list').read_text().strip()
        groups.setdefault(cache, {}).setdefault(core, []).append(cpu)
    cores = [core for row in itertools.zip_longest(*(g.values() for g in groups.values()))
             for core in row if core]
    return [cpu for row in itertools.zip_longest(*cores) for cpu in row if cpu is not None], cores


def temperature_paths():
    paths = {}
    for chip in Path('/sys/class/hwmon').glob('hwmon*'):
        if (chip / 'name').read_text().strip() == 'k10temp':
            for label in chip.glob('temp*_label'):
                paths[label.read_text().strip()] = label.with_name(label.name.replace('_label', '_input'))
    if 'Tctl' not in paths:
        raise SystemExit('Ryzen Tctl unavailable. Boot native Ubuntu and check the k10temp driver.')
    return paths


def run():
    sensors = temperature_paths()
    order, cores = cpu_order()
    if len(order) != 24 or len(cores) != 12:
        raise SystemExit('Expected the full Ryzen 5900X topology. Check CPU availability.')
    clocks = [cpu_root / f'cpu{i}/cpufreq/scaling_cur_freq' for i in order]
    energy = next((p for p in Path('/sys/class/powercap').glob('*/energy_uj')
                   if (p.parent / 'name').read_text().startswith('package')
                   and number(p) is not None), None)
    print('Package power:', energy or 'unavailable, leaving watts blank')
    plans = {}
    for n in (12, 20, 22, 23, 24):
        plans[f'auto-{n}'] = [str(n)]
        plans[f'pin-{n}'] = [str(n), ','.join(map(str, order[:n]))]
    reserved = [i for i in order if i not in cores[0]]
    plans['reserve-core'] = [str(len(reserved)), ','.join(map(str, reserved))]
    folder = base / datetime.datetime.now().strftime('results-%Y%m%d-%H%M%S')
    folder.mkdir()
    print('Saving to', folder, flush=True)
    (folder / 'system.txt').write_text(str(os.uname()) + '\n' + str(plans) + '\n' +
                                       subprocess.check_output(['lscpu'], text=True))
    scores = {}
    previous = None
    with tempfile.TemporaryDirectory() as tmp, (folder / 'sensors.csv').open('w') as log:
        for name in variants:
            binary = Path(tmp) / name
            shutil.copyfile(base / name, binary)
            binary.chmod(0o700)
        writer = csv.writer(log)
        writer.writerow(['time', 'test', *sensors, 'mean_scaling_MHz', 'package_W'])

        def sample(test):
            nonlocal previous
            temps = [number(p) for p in sensors.values()]
            if None in temps:
                raise RuntimeError('Lost temperature readings')
            freq = [v for p in clocks if (v := number(p))]
            watts = ''
            now = time.monotonic()
            joules = number(energy) if energy else None
            if joules is not None and previous and joules >= previous[1]:
                watts = round((joules-previous[1])/1e6/(now-previous[0]), 2)
            previous = (now, joules) if joules is not None else None
            writer.writerow([datetime.datetime.now().isoformat(), test,
                             *[v/1000 for v in temps],
                             round(statistics.mean(freq)/1000, 1) if freq else '', watts])
            log.flush()
            if max(temps) >= 88000:
                raise RuntimeError('Stopped at 88 C')

        def measure(name, plan, phase):
            test = f'{phase}-{name}-{plan}'
            sample(test)
            with subprocess.Popen([str(Path(tmp)/name), *plans[plan]],
                                  stdout=subprocess.PIPE, text=True) as proc:
                try:
                    while proc.poll() is None:
                        sample(test)
                        try:
                            proc.wait(timeout=0.35)
                        except subprocess.TimeoutExpired:
                            pass
                    output = proc.stdout.read()
                finally:
                    if proc.poll() is None:
                        proc.kill()
            with (folder / 'raw.txt').open('a') as raw:
                print(test, output, file=raw)
            rates = [float(v) for v in re.findall(r'nonce 2083236893 .*? ([\d.]+) MH/s', output)]
            if proc.returncode or len(rates) != 3:
                raise RuntimeError(f'Failed validation: {test}')
            scores.setdefault((phase, name, plan), []).extend(rates)
            print(test, statistics.median(rates), 'MH/s', flush=True)

        cases = list(itertools.product(variants, plans))
        random.Random(5900).shuffle(cases)
        for name, plan in cases + cases[::-1]:
            measure(name, plan, 'screen')
        _, best, placement = max(scores, key=lambda key: statistics.median(scores[key]))
        print('Repeating winner against automatic 24-worker baseline')
        for _ in range(5):
            for name, plan in [(best, placement), ('baseline', 'auto-24'),
                               ('baseline', 'auto-24'), (best, placement)]:
                measure(name, plan, 'confirm')
        with (folder / 'summary.csv').open('w') as summary:
            rows = csv.writer(summary)
            rows.writerow(['phase', 'kernel', 'placement', 'scans', 'median_MHs', 'peak_MHs'])
            for key, rates in sorted(scores.items(), key=lambda item: -statistics.median(item[1])):
                row = [*key, len(rates), round(statistics.median(rates), 3), max(rates)]
                rows.writerow(row)
                if key[0] == 'confirm':
                    print(*row)
    print('Saved', shutil.make_archive(str(folder), 'zip', folder))


if __name__ == '__main__':
    run()
