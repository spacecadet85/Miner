"""Vulkan verification. Software by default, Radeon verification by explicit request."""
import argparse
from contextlib import nullcontext
from miner_thermal import checked_celsius
import ctypes as C
import os
from pathlib import Path
import struct
import statistics
import time
import xml.etree.ElementTree as ET

from genesis_spirv import FILTER_MASK, MAX_HITS, shader
from gpu_bench import GENESIS, TARGET, reference, sensors

U, Q, P = C.c_uint32, C.c_uint64, C.c_void_p
ref = C.byref


def registry():
    paths = [Path('/usr/share/vulkan/registry/vk.xml')]
    paths += sorted(Path('/snap').glob('gnome-*/current/usr/share/vulkan/registry/vk.xml'))
    for path in paths:
        if path.is_file():
            return ET.parse(path)
    raise SystemExit('Missing Vulkan vk.xml registry')


# Use the local Khronos registry for structure layout and structure tags.
# Only the flat Vulkan 1.0 create infos used below are needed.
class Vulkan:
    def __init__(self):
        self.lib = C.CDLL('libvulkan.so.1')
        xml = registry()
        self.tags = {e.get('name'): int(e.get('value')) for e in
                     xml.findall("./enums[@name='VkStructureType']/enum") if e.get('value')}
        self.types = {e.get('name'): e for e in xml.findall("./types/type[@category='struct']")}
        self.handles = {e.findtext('name') for e in xml.findall("./types/type[@category='handle']")}
        self.keep = []
        self.layouts = {}

    def info(self, name, **fields):
        name = 'Vk' + name
        if name not in self.layouts:
            layout = []
            for member in self.types[name].findall('member'):
                if member.get('api','vulkan') == 'vulkansc':
                    continue
                key, t = member.findtext('name'), member.findtext('type')
                if '*' in ''.join(member.itertext()) or t in self.handles:
                    kind = P
                elif t in ('VkDeviceSize','size_t'):
                    kind = Q
                elif t in self.types:
                    kind = self.layouts[t][0]
                else:
                    kind = U
                layout.append((key, kind))
            tag = self.types[name].find('member').get('values')
            self.layouts[name] = type(name,(C.Structure,),{'_fields_':layout}), tag
        cls, tag = self.layouts[name]
        obj = cls()
        if tag:
            obj.sType = self.tags[tag]
        for key, value in fields.items():
            if not hasattr(obj, key):
                raise TypeError(key)
            setattr(obj, key, value)
        self.keep.append(obj)
        return obj

    def ptr(self, obj):
        self.keep.append(obj)
        return C.addressof(obj)

    def call(self, name, *args):
        fn = getattr(self.lib, 'vk'+name)
        fn.restype = None if name.startswith(('Get','Cmd','Destroy','Free','Unmap','UpdateDescriptorSets')) else C.c_int
        result = fn(*args)
        if result:
            raise RuntimeError(f'{name} returned VkResult {result}')

    def create(self, name, *args):
        out = P()
        self.call('Create'+name, *args, None, ref(out))
        return out


def verify_flags(batch, flags, packed=False, compact=False):
    if compact:
        count = flags[0]
        candidates = set(flags[1:count+1])
        if count > MAX_HITS or len(candidates) != count or any(n not in batch for n in candidates):
            raise RuntimeError('Invalid candidate list')
    hits = 0
    for lane, nonce in enumerate(batch):
        digest = reference(nonce)
        expected = (int.from_bytes(digest[-4:], 'big') & FILTER_MASK) == 0
        if compact:
            flag = nonce in candidates
        else:
            flag = (flags[lane >> 5] >> (lane & 31)) & 1 if packed else flags[lane]
        if flag != expected:
            raise RuntimeError(f'Candidate flag mismatch at {nonce}')
        hits += flag
        if expected and int.from_bytes(digest, 'little') <= TARGET:
            print('Verified target', nonce, digest[::-1].hex())
            if nonce != GENESIS:
                raise RuntimeError('Unexpected target match')
        elif nonce == GENESIS:
            raise RuntimeError('Missed genesis')
    print('Verified candidate flags, hits:', hits)


class ReplayPacer:
    """Pace completed batches; discard accumulated lag after a slow batch."""
    def __init__(self, batch_size, start, target=1_020_000_000):
        self.period = round(batch_size * 1_000_000_000 / target)
        self.deadline = start
        self.slept = 0
        self.requested = 0
        self.pauses = 0

    def wait(self, clock=time.perf_counter_ns, sleep=time.sleep):
        now = clock()
        self.deadline = max(now, self.deadline + self.period)
        if self.deadline > now:
            self.requested += self.deadline - now
            sleep((self.deadline-now) / 1e9)
            self.slept += clock() - now
            self.pauses += 1


def run():
    parser = argparse.ArgumentParser()
    modes = parser.add_mutually_exclusive_group()
    modes.add_argument('--radeon-one', action='store_true')
    modes.add_argument('--radeon-five', action='store_true')
    modes.add_argument('--software-64', action='store_true')
    modes.add_argument('--radeon-64', action='store_true')
    modes.add_argument('--software-1024', action='store_true')
    modes.add_argument('--radeon-1024', action='store_true')
    modes.add_argument('--software-timed', action='store_true')
    modes.add_argument('--radeon-timed', action='store_true')
    modes.add_argument('--software-64k', action='store_true')
    modes.add_argument('--radeon-64k', action='store_true')
    modes.add_argument('--software-scan', action='store_true')
    modes.add_argument('--radeon-scan', action='store_true')
    modes.add_argument('--software-burst', action='store_true')
    modes.add_argument('--radeon-burst', action='store_true')
    modes.add_argument('--software-packed', action='store_true')
    modes.add_argument('--radeon-packed', action='store_true')
    modes.add_argument('--software-packed-256k', action='store_true')
    modes.add_argument('--radeon-packed-256k', action='store_true')
    modes.add_argument('--software-packed-1m', action='store_true')
    modes.add_argument('--radeon-packed-1m', action='store_true')
    modes.add_argument('--radeon-list-1m', action='store_true')
    modes.add_argument('--software-list-1m', action='store_true')
    modes.add_argument('--radeon-replay-1s', action='store_true')
    modes.add_argument('--software-replay-1s', action='store_true')
    modes.add_argument('--radeon-replay-5s', action='store_true')
    modes.add_argument('--software-replay-5s', action='store_true')
    modes.add_argument('--radeon-power10-5s', action='store_true')
    modes.add_argument('--software-power10-5s', action='store_true')
    modes.add_argument('--radeon-2m-5s', action='store_true')
    modes.add_argument('--software-2m-5s', action='store_true')
    modes.add_argument('--radeon-4m-5s', action='store_true')
    modes.add_argument('--software-4m-5s', action='store_true')
    modes.add_argument('--radeon-host-4m-5s', action='store_true')
    modes.add_argument('--software-host-4m-5s', action='store_true')
    modes.add_argument('--radeon-host-4m-15s', action='store_true')
    modes.add_argument('--software-host-4m-15s', action='store_true')
    modes.add_argument('--radeon-paced-4m-15s', action='store_true')
    modes.add_argument('--software-paced-4m-15s', action='store_true')
    modes.add_argument('--radeon-paced-4m-30s', action='store_true')
    modes.add_argument('--software-paced-4m-30s', action='store_true')
    modes.add_argument('--radeon-paced-4m-60s', action='store_true')
    modes.add_argument('--software-paced-4m-60s', action='store_true')
    for backend in ('radeon', 'software'):
        for workers in (4, 8, 12, 16, 22, 23, 24):
            suffix = '' if workers == 4 else str(workers)
            modes.add_argument(f'--{backend}-combined{suffix}-5s',
                               dest='combo', action='store_const', const=(backend, workers, 1020))
        modes.add_argument(f'--{backend}-combined22-1070-5s', dest='combo',
                           action='store_const', const=(backend, 22, 1070))
        modes.add_argument(f'--{backend}-combined22-unpaced-5s', dest='combo',
                           action='store_const', const=(backend, 22, None))
    args = parser.parse_args()
    combined = args.combo is not None
    minute = args.radeon_paced_4m_60s or args.software_paced_4m_60s
    endurance = minute or args.radeon_paced_4m_30s or args.software_paced_4m_30s
    paced = (combined and args.combo[2] is not None) or endurance or args.radeon_paced_4m_15s or args.software_paced_4m_15s
    confirm = combined or paced or args.radeon_host_4m_15s or args.software_host_4m_15s
    fast_host = confirm or args.radeon_host_4m_5s or args.software_host_4m_5s
    four_m = fast_host or args.radeon_4m_5s or args.software_4m_5s
    capacity = 2048 if four_m else MAX_HITS
    double_batch = four_m or args.radeon_2m_5s or args.software_2m_5s
    power10 = double_batch or args.radeon_power10_5s or args.software_power10_5s
    five_seconds = power10 or args.radeon_replay_5s or args.software_replay_5s
    seconds = 5 if combined else 60 if minute else 30 if endurance else 15 if confirm else 5 if five_seconds else 1
    replay = five_seconds or args.radeon_replay_1s or args.software_replay_1s
    compact = replay or args.radeon_list_1m or args.software_list_1m
    million = compact or args.software_packed_1m or args.radeon_packed_1m
    expanded = million or args.software_packed_256k or args.radeon_packed_256k
    packed = expanded or args.software_packed or args.radeon_packed
    burst = packed or args.software_burst or args.radeon_burst
    scan = burst or args.software_scan or args.radeon_scan
    large = scan or args.software_64k or args.radeon_64k
    timed = large or args.software_timed or args.radeon_timed
    groups = 16 if args.software_1024 or args.radeon_1024 else 1
    if timed:
        groups = 1024 if large else 256
    if expanded:
        groups = 16384 if million else 4096
    if double_batch:
        groups = 65535 if four_m else 32768  # Stay within Vulkan baseline X limit.
    width = 64 if groups > 1 or args.software_64 or args.radeon_64 else 1
    count_per_dispatch = width * groups
    flag_words = (count_per_dispatch + 31) // 32 if packed else count_per_dispatch
    if compact:
        flag_words = 1 + capacity
    size_bytes = 4 * (1 + flag_words) if scan else 36 * count_per_dispatch
    hardware = (combined and args.combo[0] == "radeon") or args.radeon_paced_4m_60s or args.radeon_paced_4m_30s or args.radeon_paced_4m_15s or args.radeon_host_4m_15s or args.radeon_host_4m_5s or args.radeon_4m_5s or args.radeon_2m_5s or args.radeon_power10_5s or args.radeon_replay_5s or args.radeon_replay_1s or args.radeon_list_1m or args.radeon_packed_1m or args.radeon_packed_256k or args.radeon_packed or args.radeon_burst or args.radeon_scan or args.radeon_64k or args.radeon_one or args.radeon_five or args.radeon_64 or args.radeon_1024 or args.radeon_timed
    driver = 'radeon' if hardware else 'lvp'
    icd = Path(f'/usr/share/vulkan/icd.d/{driver}_icd.x86_64.json')
    if hardware and not list(Path('/dev/dri').glob('renderD*')):
        raise SystemExit('No render device accessible. No work submitted.')
    if not icd.is_file() or C.sizeof(P) != 8:
        raise SystemExit(f'Requires 64-bit Mesa and {icd}')
    os.environ['VK_ICD_FILENAMES'] = os.environ['VK_DRIVER_FILES'] = str(icd)
    os.environ['LP_NUM_THREADS'] = '1'
    temps, power = sensors()
    # Keep sysfs handles, never readings. Offset zero requests a fresh sample.
    handles = {k: p.open('rb', buffering=0) for k,p in temps.items()} if fast_host else {}
    watts = []
    peaks = {}
    junction = []

    profile = {}

    next_power = 0

    def check():
        nonlocal next_power
        tick = time.perf_counter_ns()
        if timed and hardware and power and tick >= next_power:
            if power10:
                next_power = tick + 100_000_000
            try:
                watts.append(int(power.read_text()) / 1e6)
            except (OSError, ValueError):
                pass
        after_power = time.perf_counter_ns()
        if profile:
            profile['power'] += after_power - tick
        for key, path in temps.items():
            sample = os.pread(handles[key].fileno(), 64, 0) if fast_host else path.read_text()
            value = checked_celsius(key, sample)
            if replay and key == 'amdgpu_junction':
                junction.append(value)
            peaks[key] = max(value, peaks.get(key,value))

        if profile:
            profile['temperatures'] += time.perf_counter_ns() - after_power

    check()
    v = Vulkan()
    info, ptr, call = v.info, v.ptr, v.call
    instance = v.create('Instance',ref(info('InstanceCreateInfo')))
    count, physical = U(1), P()
    call('EnumeratePhysicalDevices',instance,ref(count),ref(physical))
    if count.value != 1:
        raise SystemExit('Expected one Vulkan device')
    props = C.create_string_buffer(4096)
    call('GetPhysicalDeviceProperties',physical,props)
    name = props.raw[20:276].split(b'\0')[0].decode()
    print('Vulkan device', name, flush=True)
    if hardware:
        if struct.unpack_from('=III',props,8) != (0x1002,0x73ef,2) or 'RADV' not in name.upper():
            raise SystemExit('Expected RX 6650 XT (1002:73ef) on RADV. No work submitted.')
    elif U.from_buffer(props,16).value != 4 or 'llvmpipe' not in name.lower():
        raise SystemExit('Refusing non-lavapipe device')
    families = U()
    call('GetPhysicalDeviceQueueFamilyProperties',physical,ref(families),None)
    queues = (U*(6*families.value))()
    call('GetPhysicalDeviceQueueFamilyProperties',physical,ref(families),queues)
    if not families.value or not queues[0] & 2 or not queues[1]:
        raise SystemExit('Queue family zero lacks compute support')
    queue_info = info('DeviceQueueCreateInfo',queueCount=1,pQueuePriorities=ptr(C.c_float(1)))
    device = v.create('Device',physical,ref(info('DeviceCreateInfo',
                      queueCreateInfoCount=1,pQueueCreateInfos=ptr(queue_info))))
    queue = P()
    call('GetDeviceQueue',device,0,0,ref(queue))

    def create(kind, **kwargs):
        return v.create(kind,device,ref(info(kind+'CreateInfo',**kwargs)))

    buf = create('Buffer',size=size_bytes,usage=32)
    req = (Q*3)()
    call('GetBufferMemoryRequirements',device,buf,req)
    memprops = (U*256)()
    call('GetPhysicalDeviceMemoryProperties',physical,memprops)
    index = next(i for i in range(memprops[0]) if req[2] & (1<<i) and memprops[1+2*i]&6 == 6)
    memory, mapped = P(), P()
    call('AllocateMemory',device,ref(info('MemoryAllocateInfo',allocationSize=req[0],
         memoryTypeIndex=index)),None,ref(memory))
    call('BindBufferMemory',device,buf,memory,Q(0))
    call('MapMemory',device,memory,Q(0),Q(size_bytes),0,ref(mapped))
    binding = info('DescriptorSetLayoutBinding',descriptorType=7,descriptorCount=1,stageFlags=32)
    layout = create('DescriptorSetLayout',bindingCount=1,pBindings=ptr(binding))
    pl = create('PipelineLayout',setLayoutCount=1,pSetLayouts=ptr(layout))
    size = info('DescriptorPoolSize',type=7,descriptorCount=1)
    pool = create('DescriptorPool',maxSets=1,poolSizeCount=1,pPoolSizes=ptr(size))
    ds = P()
    call('AllocateDescriptorSets',device,ref(info('DescriptorSetAllocateInfo',
         descriptorPool=pool,descriptorSetCount=1,pSetLayouts=ptr(layout))),ref(ds))
    area = info('DescriptorBufferInfo',buffer=buf,range=size_bytes)
    write = info('WriteDescriptorSet',dstSet=ds,descriptorCount=1,descriptorType=7,pBufferInfo=ptr(area))
    call('UpdateDescriptorSets',device,1,ref(write),0,None)
    code = shader(width, scan, packed, compact, capacity)
    mod = create('ShaderModule',codeSize=len(code),pCode=ptr(C.create_string_buffer(code)))
    stage = info('PipelineShaderStageCreateInfo',stage=32,module=mod,pName=ptr(C.create_string_buffer(b'main')))
    pipeline = P()
    call('CreateComputePipelines',device,None,1,ref(info('ComputePipelineCreateInfo',
         stage=stage,layout=pl)),None,ref(pipeline))
    cp = create('CommandPool')
    cmd = P()
    call('AllocateCommandBuffers',device,ref(info('CommandBufferAllocateInfo',
         commandPool=cp,commandBufferCount=1)),ref(cmd))
    call('BeginCommandBuffer',cmd,ref(info('CommandBufferBeginInfo')))
    call('CmdBindPipeline',cmd,1,pipeline)
    call('CmdBindDescriptorSets',cmd,1,pl,0,1,ref(ds),0,None)
    call('CmdDispatch',cmd,groups,1,1)
    barrier = info('MemoryBarrier',srcAccessMask=0x40,dstAccessMask=0x2000)
    call('CmdPipelineBarrier',cmd,0x800,0x4000,0,1,ref(barrier),0,None,0,None)
    call('EndCommandBuffer',cmd)
    submit = info('SubmitInfo',commandBufferCount=1,pCommandBuffers=ptr(cmd))
    fence = create('Fence')
    cases = (GENESIS,) if args.radeon_one else (GENESIS,0,GENESIS-1,GENESIS+1,0xffffffff)
    if width == 64:
        half = count_per_dispatch // 2
        cases = range(GENESIS-half, GENESIS+half)
    durations = []
    pending = []
    if timed:
        # One warmup followed by nine separate, non-overlapping batches.
        cases = range(GENESIS-half, GENESIS-half + 10*count_per_dispatch)
    if replay:
        print(f'{count_per_dispatch} attempts per batch')
        print('Building scalar reference for three rotating ranges before timing', flush=True)
        expected_lists = {}
        for idx in range(3):
            first = cases[idx * count_per_dispatch]
            hits = set()
            for n in range(first, first + count_per_dispatch):
                digest = reference(n)
                if int.from_bytes(digest[-4:], 'big') & FILTER_MASK == 0:
                    hits.add(n)
                    if (int.from_bytes(digest,'little') <= TARGET) != (n == GENESIS):
                        raise RuntimeError('Unexpected scalar target result')
            if idx == 0 and GENESIS not in hits:
                raise RuntimeError('Missing genesis reference')
            if len(hits) > capacity:
                raise RuntimeError('Reference exceeds GPU candidate capacity')
            expected_lists[first] = hits
            check()
        starts = tuple(expected_lists)
        if combined:
            from combined import CPUReplay
            cpu = CPUReplay(starts, count_per_dispatch, check, workers=args.combo[1])
            print(f'Combined test: {cpu.workers} CPU workers plus Vulkan, five seconds', flush=True)
        print(f'Starting {seconds}-second replay, expected hit counts:', list(map(len, expected_lists.values())), flush=True)
        dispatch_ns = []
        # Collect diagnostics without console I/O in the timed loop.
        profile = {'power': 0, 'temperatures': 0}
        windows = []
        clocks = []
        busy = []
        next_sample = 0
        if junction:
            print(f'Junction before replay: {junction[-1]} C')
        junction.clear()
        previous = batches = 0
        def optional_sample(path, values, scale=1):
            try:
                values.append(int(path.read_text()) / scale)
            except (OSError, ValueError):
                pass

        def median_text(values):
            return f'{statistics.median(values):.1f}' if values else 'n/a'

        if combined and not paced:
            print('Unpaced Vulkan replay, verification and thermal checks active', flush=True)
        if paced:
            target_mhs = args.combo[2] if combined else 1020
            print(f'Pacing target {target_mhs} MH/s including pauses and verification', flush=True)
        watts.clear()
        power_start = 0
        next_power = 0
        with (cpu.running() if combined else nullcontext()):
            begin = time.perf_counter_ns()
            if combined:
                cpu.go.set()
            if paced:
                pacer = ReplayPacer(count_per_dispatch, begin, target_mhs * 1_000_000)
            wall = 0
            while wall < seconds * 1_000_000_000:
                if combined and cpu.stop.is_set():
                    raise RuntimeError('CPU worker failed')
                if hardware and power and wall >= next_sample:
                    optional_sample(power.parent/'freq1_input', clocks, 1e6)
                    optional_sample(power.parent/'device/gpu_busy_percent', busy)
                    next_sample = wall + 100_000_000
                first = starts[len(dispatch_ns) % len(starts)]
                check()
                C.memset(mapped, 0, size_bytes)
                U.from_address(mapped.value).value = first
                tick = time.perf_counter_ns()
                call('QueueSubmit',queue,1,ref(submit),fence)
                call('WaitForFences',device,1,ref(fence),1,Q(5_000_000_000))
                elapsed = time.perf_counter_ns() - tick
                check()
                call('ResetFences',device,1,ref(fence))
                expected = expected_lists[first]
                if fast_host:
                    # Copy a known bounded length once, independent of the GPU count.
                    raw = C.string_at(mapped.value + 4, 4 * (1 + len(expected)))
                    result = memoryview(raw).cast('I')
                else:
                    result = (U * flag_words).from_address(mapped.value + 4)
                count = result[0]
                if count > capacity or count != len(expected) or set(result[1:count+1]) != expected:
                    raise RuntimeError(f'Candidate list mismatch at {first}')
                dispatch_ns.append(elapsed)
                if paced:
                    pacer.wait()
                wall = time.perf_counter_ns() - begin
                if wall >= (len(windows)+1) * 1_000_000_000:
                    windows.append((wall-previous, dispatch_ns[batches:], profile,
                                    watts[power_start:], junction, clocks, busy))
                    if confirm:
                        window_rate = (len(dispatch_ns)-batches)*count_per_dispatch*1000/(wall-previous)
                        print(f'Progress {len(windows)}/{seconds}: {window_rate:.2f} MH/s, '
                              f'junction max {max(junction,default="n/a")} C', flush=True)
                    previous, batches = wall, len(dispatch_ns)
                    profile = {'power': 0, 'temperatures': 0}
                    power_start = len(watts)
                    junction, clocks, busy = [], [], []
        if sum(len(w[3]) for w in windows) != len(watts):
            raise RuntimeError('Window power counts disagree with replay total')
        for i, (duration, times, costs, power_samples, temps_j, freq, load) in enumerate(windows,1):
            n = len(times)
            work = n * count_per_dispatch * 1000
            dispatch = sum(times)
            sensors_ns = sum(costs.values())
            other = duration - dispatch - sensors_ns
            print(f'Window {i}: {n} batches in {duration/1e9:.6f} s, {work/duration:.2f} MH/s')
            print(f'  Dispatch {work/dispatch:.2f} MH/s, mean us/batch: '
                  f'submit-fence {dispatch/n/1000:.1f}, sensors {sensors_ns/n/1000:.1f}, '
                  f'other {other/n/1000:.1f}')
            print(f'  Sensor us/batch: power {costs["power"]/n/1000:.1f} '
                  f'({len(power_samples)} readings), temperatures {costs["temperatures"]/n/1000:.1f}')
            print(f'  Median samples: clock {median_text(freq)} MHz, busy {median_text(load)}%, '
                  f'power {median_text(power_samples)} W, junction max {max(temps_j,default="n/a")} C')
        total = len(dispatch_ns) * count_per_dispatch
        if combined:
            cpu_total = cpu.report(begin, wall, total, hardware, windows, count_per_dispatch)
            print('Following replay and dispatch figures cover Vulkan only.')
        rates = [count_per_dispatch * 1000 / ns for ns in dispatch_ns]
        print(f'Replay: {len(dispatch_ns)} verified batches, {total} attempts in {wall} ns')
        print(f'Replay wall rate including checks and monitoring: {total*1000/wall:.2f} MH/s')
        if paced:
            print(f'Pacing: {pacer.pauses} pauses, {pacer.slept/1e6:.2f} ms total')
            print(f'Pacing requested {pacer.requested/1e6:.2f} ms, '
                  f'excess elapsed {(pacer.slept-pacer.requested)/1e6:.2f} ms')
        if confirm:
            if watts:
                mean_w = statistics.mean(watts)
                print(f'Mean sampled GPU power {mean_w:.2f} W ({len(watts)} samples), '
                      f'estimated {mean_w*wall/total:.2f} J/GH')
            window_rates = [len(w[1])*count_per_dispatch*1000/w[0] for w in windows]
            print(f'Wall windows MH/s: min {min(window_rates):.2f}, '
                  f'median {statistics.median(window_rates):.2f}, peak {max(window_rates):.2f}')
            print(f'Windows at or above 1 GH/s: {sum(r >= 1000 for r in window_rates)}/{len(windows)}')
            if minute:
                for start in range(0,len(windows),10):
                    segment = windows[start:start+10]
                    attempts = sum(len(w[1]) for w in segment)*count_per_dispatch
                    rate = attempts*1000/sum(w[0] for w in segment)
                    hot = max((v for w in segment for v in w[4]),default='n/a')
                    print(f'Windows {start+1}-{start+len(segment)}: {rate:.2f} MH/s, junction max {hot} C')
            for label, block in [('First', windows[:5]), ('Last', windows[-5:])]:
                attempts = sum(len(w[1]) for w in block)*count_per_dispatch
                print(f'{label} {len(block)} windows: {attempts*1000/sum(w[0] for w in block):.2f} MH/s')
        print(f'Dispatch MH/s: median {statistics.median(rates):.2f}, peak {max(rates):.2f}, '
              f'aggregate {total*1000/sum(dispatch_ns):.2f}')
        print('Sampled GPU power1_average peak (W):', max(watts,default='unavailable'))
        print(f'Throttle status unavailable. {seconds}-second replay only.')
    for offset in range(0, 0 if replay else len(cases), count_per_dispatch):
        if burst and offset == count_per_dispatch:
            print('Starting nine batches with deferred CPU verification', flush=True)
            profile = dict.fromkeys(('power','temperatures','buffer prep','fence reset','flag copies'), 0)
            burst_start = time.perf_counter_ns()
        batch = cases[offset:offset+count_per_dispatch]
        check()
        prep_start = time.perf_counter_ns()
        C.memset(mapped,0,size_bytes)
        if scan:
            U.from_address(mapped.value).value = batch[0]
        else:
            for lane, nonce in enumerate(batch):
                C.memmove(mapped.value+36*lane,struct.pack('>I',nonce),4)
        if not burst or not offset:
            print(f'Submitting {groups} group(s) of {width} invocation(s) starting at nonce {batch[0]}', flush=True)
        start_ns = time.perf_counter_ns()
        call('QueueSubmit',queue,1,ref(submit),fence)
        call('WaitForFences',device,1,ref(fence),1,Q(5_000_000_000))
        elapsed_ns = time.perf_counter_ns() - start_ns
        check()
        reset_start = time.perf_counter_ns()
        call('ResetFences',device,1,ref(fence))
        if profile:
            profile['fence reset'] += time.perf_counter_ns() - reset_start
            profile['buffer prep'] += start_ns - prep_start
        if scan:
            flags = (U * flag_words).from_address(mapped.value + 4)
            if compact and flags[0] > capacity:
                raise RuntimeError('Candidate overflow, discarding run')
            if burst and offset:
                # Preserve each completed result before reusing the mapped buffer.
                copy_start = time.perf_counter_ns()
                pending.append((batch, bytes(flags)))
                profile['flag copies'] += time.perf_counter_ns() - copy_start
            else:
                verify_flags(batch, flags, packed, compact)
        else:
            for lane, nonce in enumerate(batch):
                raw = C.string_at(mapped.value + 36*lane + 4, 32)
                digest = struct.pack('>8I', *struct.unpack('<8I',raw))
                if digest != reference(nonce) or (int.from_bytes(digest,'little') <= TARGET) != (nonce == GENESIS):
                    raise RuntimeError(f'Verification failed for {nonce} at lane {lane}')
                if width == 1 or nonce == GENESIS:
                    print('Verified',nonce,digest[::-1].hex(),flush=True)
        if timed and offset:
            durations.append(elapsed_ns)
            if not burst:
                print(f'Verified timed batch {len(durations)}: {elapsed_ns} ns')
    if burst and not replay:
        wall_ns = time.perf_counter_ns() - burst_start
        if len(pending) != 9:
            raise RuntimeError('Incomplete burst')
        for i, (batch, saved) in enumerate(pending, 1):
            verify_flags(batch, memoryview(saved).cast('I'), packed, compact)
            print(f'Verified timed batch {i}: {durations[i-1]} ns')
    for handle in handles.values():
        handle.close()
    call('UnmapMemory',device,memory)
    for kind, handle in [('Fence',fence),('CommandPool',cp),('Pipeline',pipeline),
                         ('ShaderModule',mod),('DescriptorPool',pool),('PipelineLayout',pl),
                         ('DescriptorSetLayout',layout),('Buffer',buf)]:
        call('Destroy'+kind,device,handle,None)
    call('FreeMemory',device,memory,None)
    call('DestroyDevice',device,None)
    call('DestroyInstance',instance,None)
    if timed and not replay:
        rates = [count_per_dispatch * 1000 / ns for ns in durations]
        completed = len(durations) * count_per_dispatch
        print(f'Submit to fence, excluding warmup: {completed} hashes in {sum(durations)} ns')
        print(f'MH/s: median {statistics.median(rates):.2f}, peak {max(rates):.2f}, '
              f'aggregate {completed * 1000 / sum(durations):.2f}')
        if burst:
            print(f'Result bytes copied: {sum(len(saved) for _, saved in pending)}')
            profile['submit to fence'] = sum(durations)
            profile['other'] = wall_ns - sum(profile.values())
            for phase, ns in profile.items():
                print(f'Burst {phase}: {ns} ns ({100*ns/wall_ns:.1f}%)')
            print(f'Burst wall time including monitoring and copies: {wall_ns} ns, '
                  f'{completed * 1000 / wall_ns:.2f} MH/s')
        print('Sampled GPU power1_average peak (W):',max(watts,default='unavailable'))
        print('Throttle status unavailable. Short dispatch test only.')
    print('Sampled maxima (C)',peaks)
    if replay:
        if combined:
            print(f'PASS: {cpu_total} SHA-NI and {total} Vulkan attempts on disjoint replay ranges')
        else:
            print(f'PASS: {total} replayed candidate decisions verified on {name}')
        return
    unit = 'candidate flags' if scan else 'hashes'
    if compact:
        unit = 'candidate decisions'
    print(f'PASS: {len(cases)}/{len(cases)} {unit} verified on {name}')


if __name__ == '__main__':
    run()
