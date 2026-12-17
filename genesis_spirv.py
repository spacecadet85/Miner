"""Emit a one-dimensional Vulkan 1.0 SHA-256d verification shader."""
import re
import struct
from pathlib import Path


FILTER_MASK = 0xf0ff  # 12 high target bits in the final big-endian digest word


MAX_HITS = 1024


def shader(width=1, scan=False, packed=False, compact=False, capacity=MAX_HITS):
    if compact and not scan:
        raise ValueError("Compact output requires scan mode")
    if packed and not scan:
        raise ValueError("Packed flags require scan mode")
    if width not in (1, 64) or (scan and width != 64):
        raise ValueError(width)
    root = Path(__file__).resolve().parent
    declarations, body = [], []
    constants = {}
    next_id = 10

    def fresh():
        nonlocal next_id
        next_id += 1
        return next_id

    def ins(op, *args):
        return [((len(args)+1) << 16) | op, *args]

    def const(n):
        if n not in constants:
            constants[n] = fresh()
            declarations.extend(ins(43, 3, constants[n], n))
        return constants[n]

    def emit(op, *args, ty=3):
        result = fresh()
        body.extend(ins(op, ty, result, *args))
        return result

    # Each invocation owns one nine-word record in binding 0.
    interface = []
    if width > 1:
        vec3, input_type, lane = fresh(), fresh(), fresh()
        interface.append(lane)
        global_x = emit(81, emit(61, lane, ty=vec3), 0)  # GlobalInvocationId.x
        base = emit(132, global_x, const(9))

    def ptr(i):
        index = const(i) if width == 1 else add(base, const(i))
        return emit(65, 8, const(0), index, ty=7)

    def add(a, *args):
        for b in args:
            a = emit(128, a, b)
        return a

    def xor(a, b):
        return emit(198, a, b)

    def both(a, b):
        return emit(199, a, b)

    def sigma(x, a, b, c):
        def rot(n):
            right = emit(194, x, const(abs(n)))
            return right if n < 0 else emit(197, right, emit(196, x, const(32-n)))
        return xor(xor(rot(a), rot(b)), rot(c))

    def table(file, marker, size):
        text = (root/file).read_text().split(marker, 1)[1].split('}', 1)[0]
        values = re.findall(r'0x[0-9a-fA-F]+', text)
        if len(values) != size:
            raise ValueError(marker)
        return [const(int(v, 16)) for v in values]

    k = table('miner.cpp', 'Word K[] =', 64)
    iv = table('miner.cpp', 'State initial', 8)
    mid = table('gpu.cl', 'uint mid[8]', 8)

    def compress(state, w):
        a,b,c,d,e,f,g,h = state
        for i in range(64):
            if i >= 16:
                w.append(add(w[i-16], sigma(w[i-15],7,18,-3),
                             w[i-7], sigma(w[i-2],17,19,-10)))
            choice = xor(g, both(e, xor(f,g)))
            majority = xor(both(a,b), both(c,xor(a,b)))
            t = add(h, sigma(e,6,11,25), choice, k[i], w[i])
            u = add(sigma(a,2,13,22), majority)
            a,b,c,d,e,f,g,h = add(t,u),a,b,c,add(d,t),e,f,g
        return list(map(add, state, (a,b,c,d,e,f,g,h)))

    if scan:
        # Word zero is the dispatch start. Each lane can flag its own slot.
        boolean = fresh()
        n = add(emit(61, emit(65, 8, const(0), const(0), ty=7)), global_x)
        def shift(x, bits):
            return emit(196 if bits > 0 else 194, x, const(abs(bits)))
        nonce = add(shift(n,24), shift(both(n,const(0xff00)),8),
                    both(shift(n,-8),const(0xff00)), shift(n,-24))
    else:
        nonce = emit(61, ptr(0))
    pad = const(0x80000000)
    first = compress(mid, list(map(const, (0x4b1e5e4a,0x29ab5f49,0xffff001d)))
                     + [nonce,pad] + [const(0)]*10 + [const(640)])
    digest = compress(iv, first + [pad] + [const(0)]*6 + [const(256)])
    if scan:
        hit = emit(170, both(digest[7],const(FILTER_MASK)), const(0), ty=boolean)
        write, done = fresh(), fresh()
        body.extend(ins(247,done,0) + ins(250,hit,write,done) + ins(248,write))
        if compact:
            # Buffer holds start, total hits, then bounded nonce slots.
            counter = emit(65, 8, const(0), const(1), ty=7)
            ticket = emit(234, counter, const(1), const(0), const(1))  # AtomicIAdd
            fits = emit(176, ticket, const(capacity), ty=boolean)
            store, merge = fresh(), fresh()
            body.extend(ins(247,merge,0) + ins(250,fits,store,merge) + ins(248,store))
            slot = emit(65, 8, const(0), add(ticket,const(2)), ty=7)
            body.extend(ins(62,slot,n) + ins(249,merge) + ins(248,merge))
        else:
            index = emit(194, global_x, const(5)) if packed else global_x
            slot = emit(65, 8, const(0), add(index,const(1)), ty=7)
            if packed:
                # Adjacent hits can share a word. Device-scope relaxed OpAtomicOr
                # preserves all bits. The existing barrier makes them host-visible.
                mask = emit(196, const(1), both(global_x, const(31)))
                emit(241, slot, const(1), const(0), mask)
            else:
                body.extend(ins(62,slot,const(1)))
        body.extend(ins(249,done) + ins(248,done))
    else:
        for i, word in enumerate(digest, 1):
            body.extend(ins(62, ptr(i), word))

    words = [0x07230203, 0x10000, 0, next_id+1, 0]
    words += ins(17,1) + ins(14,0,1)  # Shader, Logical GLSL450
    words += ins(15,5,9,0x6e69616d,0,*interface) + ins(16,9,17,width,1,1)  # main, LocalSize
    if width > 1:
        words += ins(71,lane,11,28)  # BuiltIn GlobalInvocationId
    words += ins(71,4,6,4) + ins(72,5,0,35,0) + ins(71,5,3)  # BufferBlock
    words += ins(71,8,34,0) + ins(71,8,33,0)
    words += ins(19,1) + ins(33,2,1) + ins(21,3,32,0)
    words += ins(29,4,3) + ins(30,5,4) + ins(32,6,2,5) + ins(32,7,2,3)
    if width > 1:
        words += ins(23,vec3,3,3) + ins(32,input_type,1,vec3) + ins(59,input_type,lane,1)
    if scan:
        words += ins(20,boolean)
    words += ins(59,6,8,2) + declarations
    words += ins(54,1,9,0,2) + ins(248,10) + body + ins(253) + ins(56)
    return struct.pack('<%dI' % len(words), *words)
