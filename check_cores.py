"""Short one-worker SHA-NI checks on each physical Ryzen core."""
import datetime
import shutil
import statistics
import subprocess
import tempfile
import time
from pathlib import Path
from v2.bench_v2 import cpu_order, temperature_paths

def main():
    sensors = temperature_paths()
    _, cores = cpu_order()
    if len(cores) != 12 or not {'Tctl','Tccd1','Tccd2'} <= sensors.keys():
        raise RuntimeError('Expected 12 cores and all three Ryzen sensors')
    folder = Path(datetime.datetime.now().strftime('cores-%Y%m%d-%H%M%S'))
    folder.mkdir()
    print(folder, flush=True)
    peaks = dict.fromkeys(sensors, 0)
    with tempfile.TemporaryDirectory() as tmp, (folder/'raw.txt').open('w') as raw, (folder/'temps.csv').open('w') as log:
        binary = Path(tmp)/'early'
        shutil.copyfile(Path(__file__).parent/'v2/early', binary)
        binary.chmod(0o700)
        print('time','cpu',*sensors,sep=',',file=log)
        def sample(cpu):
            temps = {k:int(p.read_text())/1000 for k,p in sensors.items()}
            print(time.time(),cpu,*temps.values(),sep=',',file=log,flush=True)
            for k,t in temps.items():
                peaks[k] = max(peaks[k],t)
                if not 0 < t < 88:
                    raise RuntimeError(f'Stopped at {k} {t} C')
        for cpu,*_ in cores:
            sample(cpu)
            print('CPU',cpu,file=raw,flush=True)
            with subprocess.Popen(['taskset','-c',str(cpu),str(binary),'1',str(cpu)],
                                  stdout=subprocess.PIPE, text=True) as proc:
                try:
                    while proc.poll() is None:
                        sample(cpu)
                        try:
                            proc.wait(timeout=.1)
                        except subprocess.TimeoutExpired:
                            pass
                    sample(cpu)
                    output = proc.stdout.read()
                finally:
                    if proc.poll() is None:
                        proc.kill()
            print(output,file=raw,flush=True)
            rates = [float(line.split()[-2]) for line in output.splitlines()
                     if line.startswith('nonce 2083236893 ') and line.endswith(' MH/s')]
            if proc.returncode or len(rates)!=3:
                raise RuntimeError(output)
            print(cpu, statistics.median(rates), 'MH/s median',flush=True)
            time.sleep(.5)
        print('PASS',peaks)

if __name__ == '__main__':
    main()
