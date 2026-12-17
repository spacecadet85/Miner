#!/usr/bin/env python3
"""Offline Radeon SHA-256d benchmark. Run from the shared Miner directory."""
import argparse
from miner_thermal import checked_celsius, require_channels
import csv
import datetime
import hashlib
import re
import statistics
import struct
import time
from pathlib import Path


ROOT = Path(__file__).resolve().parent
GENESIS = 2083236893
HEADER = bytes.fromhex('01000000' + '00'*32 +
    '3ba3edfd7a7b12b27ac72c3e67768f617fc81bc3888a51323a9fb8aa4b1e5e4a29ab5f49ffff001d')
TARGET = 0xffff << 208


def reference(nonce):
    first = hashlib.sha256(HEADER + struct.pack('<I', nonce)).digest()
    return hashlib.sha256(first).digest()


def source():
    cpp = (ROOT/'miner.cpp').read_text()
    code = ''
    for name, marker, count in [('K', 'Word K[] =', 64), ('IV', 'State initial', 8)]:
        values = re.findall(r'0x[0-9a-fA-F]+', cpp.split(marker, 1)[1].split('}', 1)[0])
        if len(values) != count:
            raise ValueError('Check SHA constants in miner.cpp')
        code += '__constant uint '+name+'[]={'+','.join(values)+'};\n'
    # Literal indices keep the 16-word schedule eligible for GPU registers.
    steps = [f'ROUND({i});' for i in range(64)]
    expanded = '\n'.join(steps[:61] + ['if (rounds == 64) {'] + steps[61:] + ['}'])
    return code + (ROOT/'gpu.cl').read_text().replace('/* EXPAND_ROUNDS */', expanded)


def sensors():
    temperatures = {}
    power = None
    for hw in Path('/sys/class/hwmon').glob('hwmon*'):
        chip = (hw/'name').read_text().strip()
        if chip not in ('amdgpu', 'k10temp'):
            continue
        for path in hw.glob('temp*_input'):
            label = path.with_name(path.name.replace('_input', '_label'))
            name = label.read_text().strip() if label.exists() else path.stem
            temperatures[chip+'_'+name] = path
        if chip == 'amdgpu':
            power = hw/'power1_average'
    require_channels(temperatures)
    return temperatures, power


def main():
    import numpy as np
    import pyopencl as cl
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--verify-cpu', action='store_true', help='OpenCL correctness check only')
    args = parser.parse_args()
    kind = cl.device_type.CPU if args.verify_cpu else cl.device_type.GPU
    devices = [d for p in cl.get_platforms() for d in p.get_devices(kind)]
    for d in devices:
        print(d.platform.name, d.name, d.driver_version)
    if not args.verify_cpu:
        devices = [d for d in devices if d.vendor_id == 0x1002]
        if devices and all(d.platform.name.lower() == "clover" for d in devices):
            raise SystemExit("Clover disabled after RX 6650 XT GPU reset. No GPU work submitted.")
        devices = [d for d in devices if d.platform.name.lower() != "clover"]
    if not devices:
        raise SystemExit('No matching OpenCL device. Run clinfo -l and check the Radeon runtime.')
    device = devices[0]
    ctx = cl.Context([device])
    queue = cl.CommandQueue(ctx)
    program = cl.Program(ctx, source()).build()
    verify, scan = program.verify, program.scan
    data = np.empty((256, 9), dtype=np.uint32)
    buf = cl.Buffer(ctx, cl.mem_flags.READ_WRITE, data.nbytes)
    for start in (0, GENESIS-127, 0xffffff00):
        verify(queue, (256,), None, np.uint32(start), buf)
        cl.enqueue_copy(queue, data, buf)
        for i, row in enumerate(data):
            expected = struct.unpack('>8I', reference(start+i))
            if tuple(row[:8]) != expected or row[8] != expected[7]:
                raise RuntimeError(f'Digest mismatch at nonce {start+i}')
    hits = np.zeros(65, dtype=np.uint32)

    def launch(start, count, group):
        hits[0] = 0
        cl.enqueue_copy(queue, buf, hits)
        scan(queue, (count,), (group,), np.uint32(start), buf)
        cl.enqueue_copy(queue, hits, buf)
        if hits[0] > 64:
            raise RuntimeError('Candidate buffer overflow')
        valid = []
        for value in hits[1:1+int(hits[0])]:
            nonce = int(value)
            digest = reference(nonce)
            if (nonce-start) % 2**32 >= count or digest[-4:] != bytes(4):
                raise RuntimeError('Invalid GPU candidate')
            if int.from_bytes(digest, 'little') <= TARGET:
                valid.append(nonce)
        if (GENESIS-start) % 2**32 < count and GENESIS not in valid:
            raise RuntimeError('Missed genesis nonce')

    limit = min(device.max_work_item_sizes[0],
                scan.get_work_group_info(cl.kernel_work_group_info.WORK_GROUP_SIZE, device))
    groups = [n for n in (32,64,128,256) if n <= limit]
    if not groups:
        raise SystemExit('No supported group size')
    for group in groups:
        launch(GENESIS-123, 4096, group)
    print('Verified 768 full digests, shortened final words and genesis recovery.')
    if args.verify_cpu:
        return

    temps, power = sensors()
    folder = ROOT / datetime.datetime.now().strftime('gpu-%Y%m%d-%H%M%S')
    folder.mkdir()
    info = f'{device.platform.name} | {device.name} | {device.driver_version} | {device.max_compute_units} CUs'
    (folder/'device.txt').write_text(info+'\n')
    print(info, folder, flush=True)
    with (folder/'samples.csv').open('w') as log, (folder/'summary.txt').open('w') as summary:
        writer = csv.writer(log)
        writer.writerow(['time','phase','group','start','count','seconds','GPU_W',*temps])

        def sample(phase, group, start, count, seconds):
            values = [checked_celsius(k, p.read_text()) for k,p in temps.items()]
            try:
                watts = int(power.read_text())/1e6
            except OSError:
                watts = ''
            writer.writerow([datetime.datetime.now().isoformat(),phase,group,start,count,seconds,watts,*values])
            log.flush()

        def report(message):
            print(message, flush=True)
            print(message, file=summary, flush=True)

        nonce = 0
        count = 1 << 24

        def measure(phase, group, duration):
            nonlocal nonce
            sample(phase,group,nonce,0,0)
            begin = time.monotonic()
            total = 0
            while time.monotonic()-begin < duration:
                tick = time.monotonic()
                launch(nonce,count,group)
                sample(phase,group,nonce,count,time.monotonic()-tick)
                nonce = (nonce+count) % 2**32
                total += count
            rate = total/(time.monotonic()-begin)/1e6
            report(f'{phase} group={group} {rate:.2f} MH/s')
            return rate

        measure('warmup',groups[0],3)
        rates = {g:[] for g in groups}
        for order in (groups,groups[::-1],groups):
            for group in order:
                rates[group].append(measure('screen',group,3))
        winner = max(groups,key=lambda g:statistics.median(rates[g]))
        rate = measure('confirmation',winner,60)
        report(f'GPU-only 60-second result {rate/1000:.4f} GH/s. Target reached: {rate >= 1000}')


if __name__ == '__main__':
    main()
