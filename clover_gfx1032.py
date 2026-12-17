"""Run this Jammy Clover benchmark with a private libclc directory."""
import os
from pathlib import Path
import subprocess
import sys
import shutil

clc = Path('/usr/lib/clc')
suffix = '-amdgcn-mesa-mesa3d.bc'
missing = 'gfx1032' + suffix
driver = Path('/usr/lib/x86_64-linux-gnu/libMesaOpenCL.so.1')


def needed():
    return (driver.exists() and not (clc / missing).exists()
            and any(p.read_text().strip() == '0x73ef'
                    for p in Path('/sys/class/drm').glob('card[0-9]*/device/device'))
            and [p.name for p in Path('/etc/OpenCL/vendors').glob('*.icd')] == ['mesa.icd'])


def prepare(folder):
    shared = (clc / ('gfx906' + suffix)).resolve(strict=True)
    if shared != clc / ('tahiti' + suffix):
        raise SystemExit('Unexpected libclc layout, cannot apply Clover workaround')
    # Keep the ELF string length and all offsets unchanged. Only redirect
    # the standalone bitcode directory in the temporary driver copy.
    original = b'/usr/lib/clc/\0'
    private = os.fsencode(folder) + b'/\0'
    data = driver.read_bytes()
    if len(private) != len(original) or data.count(original) != 1:
        raise SystemExit('Unexpected Clover library layout')
    for entry in clc.iterdir():
        (folder / entry.name).symlink_to(entry)
    (folder / missing).symlink_to(shared)
    local = folder / driver.name
    local.write_bytes(data.replace(original, private))
    (folder / 'mesa.icd').write_text(str(local) + '\n')
    print(f'Temporary Clover workaround: {missing} -> {shared}', flush=True)


if __name__ == "__main__":
    raise SystemExit("Clover workaround disabled after RX 6650 XT GPU reset.")
