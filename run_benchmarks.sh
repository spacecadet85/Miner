#!/bin/bash
set -euo pipefail
cd "$(dirname "$0")"
g++ -O3 -std=c++20 -pthread -DMINER_ASM miner.cpp sha_pair.S -o /tmp/miner-asm
python3 - <<'PY'
import csv, datetime, os, pathlib, subprocess, time
path = pathlib.Path
sensors = {}
for hw in path('/sys/class/hwmon').glob('hwmon*'):
    if (hw/'name').read_text().strip() == 'k10temp':
        for label in hw.glob('temp*_label'):
            sensors[label.read_text().strip()] = label.with_name(label.name.replace('_label','_input'))
if 'Tctl' not in sensors:
    raise SystemExit('Missing Ryzen Tctl sensor. Check the k10temp driver.')
stamp = datetime.datetime.now().strftime('%Y%m%d-%H%M%S')
def sample():
    values = [int(p.read_text())/1000 for p in sensors.values()]
    writer.writerow([datetime.datetime.now().isoformat(), *values])
    log.flush()
    if max(values) >= 88:
        raise SystemExit('Stopped at 88 C')
with open('linux-'+stamp+'.csv','x') as log, open('linux-'+stamp+'.txt','x') as results:
    writer = csv.writer(log)
    writer.writerow(['time', *sensors])
    subprocess.run(['lscpu'],stdout=results,check=True)
    print(os.uname(),file=results,flush=True)
    for workers in (12,22,24,24,22,12):
        sample()
        with subprocess.Popen(['/tmp/miner-asm',str(workers)],stdout=results) as proc:
            try:
                while proc.poll() is None:
                    sample()
                    time.sleep(0.5)
            finally:
                if proc.poll() is None:
                    proc.terminate()
            if proc.returncode:
                raise SystemExit('Benchmark failed')
        print('Completed',workers,'workers')
print('Results in linux-'+stamp+'.txt and .csv')
PY
