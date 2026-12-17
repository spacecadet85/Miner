#include <cstddef>
#include <algorithm>
#include <string>
#include <string_view>
#include <array>
#include <bit>
#include <chrono>
#include <cstdio>
#include <cstdlib>
#include <iostream>
#include <thread>
#include <vector>
#include <immintrin.h>

#ifdef _WIN32
#define NOMINMAX
#include <windows.h>
#else
#include <sched.h>
#endif
#include <sstream>
#include <stdexcept>

#ifdef _MSC_VER
#include <intrin.h>
#define SHA_TARGET
uint32_t swapWord(uint32_t x) { return _byteswap_ulong(x); }
bool hasSha() {
    int regs[4];
    __cpuid(regs,0);
    if(regs[0]<7) return false;
    __cpuid(regs,1);
    if(!(regs[2] & (1<<9))) return false;
    __cpuidex(regs,7,0);
    return (regs[1] & (1<<29))!=0;
}
#else
#define SHA_TARGET __attribute__((target("sha,ssse3")))
uint32_t swapWord(uint32_t x) { return __builtin_bswap32(x); }
bool hasSha() { return __builtin_cpu_supports("sha") && __builtin_cpu_supports("ssse3"); }
#endif

void pinWorker(int cpu) {
#ifdef _WIN32
    if(cpu>=int(sizeof(DWORD_PTR)*8) ||
       !SetThreadAffinityMask(GetCurrentThread(),DWORD_PTR{1}<<cpu))
        throw std::runtime_error("Windows CPU affinity failed");
#else
    if(cpu>=CPU_SETSIZE) throw std::out_of_range("CPU index");
    cpu_set_t mask;
    CPU_ZERO(&mask);
    CPU_SET(cpu,&mask);
    if(sched_setaffinity(0,sizeof(mask),&mask)!=0)
        throw std::runtime_error("Linux CPU affinity failed");
#endif
}

std::vector<int> parsePlacement(const char* list,int workers) {
    std::istringstream input(list);
    std::vector<int> cpus;
    std::string token;
    while(std::getline(input,token,',')) {
        size_t used=0;
        int cpu=std::stoi(token,&used);
        if(cpu<0 || used!=token.size() || std::find(cpus.begin(),cpus.end(),cpu)!=cpus.end())
            throw std::invalid_argument("Expected distinct nonnegative CPU indices");
        cpus.push_back(cpu);
    }
    if(cpus.size()!=size_t(workers)) throw std::invalid_argument("Specify one CPU per worker");
    return cpus;
}

using Word = uint32_t;
using State = std::array<Word,8>;
using Block = std::array<Word,16>;
constexpr State initial{0x6a09e667,0xbb67ae85,0x3c6ef372,0xa54ff53a,
                        0x510e527f,0x9b05688c,0x1f83d9ab,0x5be0cd19};
constexpr Word K[] = {
    0x428a2f98, 0x71374491, 0xb5c0fbcf, 0xe9b5dba5, 0x3956c25b, 0x59f111f1, 0x923f82a4, 0xab1c5ed5, 
    0xd807aa98, 0x12835b01, 0x243185be, 0x550c7dc3, 0x72be5d74, 0x80deb1fe, 0x9bdc06a7, 0xc19bf174, 
    0xe49b69c1, 0xefbe4786, 0xfc19dc6, 0x240ca1cc, 0x2de92c6f, 0x4a7484aa, 0x5cb0a9dc, 0x76f988da, 
    0x983e5152, 0xa831c66d, 0xb00327c8, 0xbf597fc7, 0xc6e00bf3, 0xd5a79147, 0x6ca6351, 0x14292967, 
    0x27b70a85, 0x2e1b2138, 0x4d2c6dfc, 0x53380d13, 0x650a7354, 0x766a0abb, 0x81c2c92e, 0x92722c85, 
    0xa2bfe8a1, 0xa81a664b, 0xc24b8b70, 0xc76c51a3, 0xd192e819, 0xd6990624, 0xf40e3585, 0x106aa070, 
    0x19a4c116, 0x1e376c08, 0x2748774c, 0x34b0bcb5, 0x391c0cb3, 0x4ed8aa4a, 0x5b9cca4f, 0x682e6ff3, 
    0x748f82ee, 0x78a5636f, 0x84c87814, 0x8cc70208, 0x90befffa, 0xa4506ceb, 0xbef9a3f7, 0xc67178f2
};

State scalar(State state, const Block& block) {
    using std::rotr;
    Word w[64];
    std::copy(block.begin(),block.end(),w);
    for(int i=16;i<64;++i) {
        Word x=w[i-15], y=w[i-2];
        w[i]=w[i-16]+(rotr(x,7)^rotr(x,18)^(x>>3))+w[i-7]
             +(rotr(y,17)^rotr(y,19)^(y>>10));
    }
    auto [a,b,c,d,e,f,g,h]=state;
    for(int i=0;i<64;++i) {
        Word t1=h+(rotr(e,6)^rotr(e,11)^rotr(e,25))+((e&f)^(~e&g))+K[i]+w[i];
        Word t2=(rotr(a,2)^rotr(a,13)^rotr(a,22))+((a&b)^(a&c)^(b&c));
        h=g; g=f; f=e; e=d+t1;
        d=c; c=b; b=a; a=t1+t2;
    }
    State result{a,b,c,d,e,f,g,h};
    for(int i=0;i<8;++i) result[i]+=state[i];
    return result;
}

SHA_TARGET
State accelerated(State s,const Block& block) {
    // SHA256RNDS2 expects ABEF and CDGH from high to low lanes.
    auto abef=_mm_set_epi32(s[0],s[1],s[4],s[5]);
    auto cdgh=_mm_set_epi32(s[2],s[3],s[6],s[7]);
    __m128i words[4];
    for(int i=0;i<16;++i) {
        auto& w=words[i%4];
        if(i<4) w=_mm_loadu_si128((const __m128i*)&block[4*i]);
        else {
            w=_mm_sha256msg1_epu32(w,words[(i+1)%4]);
            auto last=words[(i+3)%4];
            w=_mm_add_epi32(w,_mm_alignr_epi8(last,words[(i+2)%4],4));
            w=_mm_sha256msg2_epu32(w,last);
        }
        auto wk=_mm_add_epi32(w,_mm_loadu_si128((const __m128i*)&K[4*i]));
        cdgh=_mm_sha256rnds2_epu32(cdgh,abef,wk);
        abef=_mm_sha256rnds2_epu32(abef,cdgh,_mm_shuffle_epi32(wk,0x0e));
    }
    Word x[4],y[4];
    _mm_storeu_si128((__m128i*)x,abef);
    _mm_storeu_si128((__m128i*)y,cdgh);
    State result{x[3],x[2],y[3],y[2],x[1],x[0],y[1],y[0]};
    for(int i=0;i<8;++i) result[i]+=s[i];
    return result;
}

// Genesis header in SHA word order. Only the nonce changes.
constexpr Block first{0x01000000,0,0,0,0,0,0,0,0,0x3ba3edfd,0x7a7b12b2,
    0x7ac72c3e,0x67768f61,0x7fc81bc3,0x888a5132,0x3a9fb8aa};
constexpr Word genesis=2083236893;
using Compress=State(*)(State,const Block&);
State hash(Compress compress,State mid,Word nonce) {
    Block tail{0x4b1e5e4a,0x29ab5f49,0xffff001d,swapWord(nonce),0x80000000};
    tail[15]=640;
    auto inner=compress(mid,tail);
    Block outer{};
    std::copy(inner.begin(),inner.end(),outer.begin());
    outer[8]=0x80000000;
    outer[15]=256;
    return compress(initial,outer);
}

State display(State raw) {
    State out;
    for(int i=0;i<8;++i) out[i]=swapWord(raw[7-i]);
    return out;
}

#ifndef MINER_LANES
#define MINER_LANES 2
#endif
constexpr int lanes=MINER_LANES;
static_assert(lanes>=2 && lanes<=4);

// Keep independent chains in flight. Only the high target word is
// needed on the hot path. Recompute rare candidates for full comparison.
SHA_TARGET
__m128i firstTwo(const State& mid) {
    auto a=_mm_set_epi32(mid[0],mid[1],mid[4],mid[5]);
    auto c=_mm_set_epi32(mid[2],mid[3],mid[6],mid[7]);
    // Only W0 and W1 contribute to the first two rounds.
    auto wk=_mm_set_epi32(0,0,K[1]+0x29ab5f49u,K[0]+0x4b1e5e4au);
    return _mm_sha256rnds2_epu32(c,a,wk);
}

#ifdef MINER_ASM
static_assert(lanes==2);
struct alignas(16) ScanState {
    State packed;
    __m128i cached;
    Word stride;
    Word remaining;
};
static_assert(offsetof(ScanState,cached)==32 && offsetof(ScanState,stride)==48 &&
              offsetof(ScanState,remaining)==52);
extern "C" uint64_t sha_pair(Word nonce,ScanState* scan,const Word* constants);

ScanState makeScan(const State& mid,__m128i cached,Word stride,Word pairs) {
    return {{mid[5],mid[4],mid[1],mid[0],mid[7],mid[6],mid[3],mid[2]},
            cached,stride,pairs};
}

std::array<Word,2> batchFilter(const State& mid,Word nonce,__m128i cached) {
    auto scan=makeScan(mid,cached,2,1);
    return std::bit_cast<std::array<Word,2>>(sha_pair(nonce,&scan,K));
}

void verifyRange(const State& mid) {
    // Place the known solution in either lane, with two pairs left to resume.
    for(Word lane=0;lane<2;++lane) {
        auto scan=makeScan(mid,firstTwo(mid),14,6);
        Word start=genesis-42-lane;
        auto high=std::bit_cast<std::array<Word,2>>(sha_pair(start,&scan,K));
        if(scan.remaining!=2 || high[lane]!=0) std::abort();
        high=std::bit_cast<std::array<Word,2>>(sha_pair(start+56,&scan,K));
        if(scan.remaining!=0) std::abort();
        for(Word j=0;j<2;++j)
            if(high[j]!=hash(scalar,mid,start+70+j)[7]) std::abort();
    }
}
#else
SHA_TARGET
std::array<Word,lanes> batchFilter(const State& mid, Word nonce, __m128i cached) {
    __m128i a[lanes], c[lanes], w[lanes][4];
    for(int lane=0;lane<lanes;++lane) {
        w[lane][0]=_mm_set_epi32(swapWord(nonce+lane),0xffff001d,0x29ab5f49,0x4b1e5e4a);
        w[lane][1]=_mm_set_epi32(0,0,0,0x80000000);
        w[lane][2]=_mm_setzero_si128();
        w[lane][3]=_mm_set_epi32(640,0,0,0);
    }
    std::array<Word,lanes> high{};
    #pragma GCC unroll 2
    for(int pass=0;pass<2;++pass) {
        const State& s=pass ? initial : mid;
        auto abef=_mm_set_epi32(s[0],s[1],s[4],s[5]);
        auto cdgh=_mm_set_epi32(s[2],s[3],s[6],s[7]);
        std::fill_n(a,lanes,abef);
        std::fill_n(c,lanes,cdgh);
        #pragma GCC unroll 16
        for(int i=0;i<16;++i) {
            #pragma GCC unroll 4
            for(int lane=0;lane<lanes;++lane) {
                auto& ring=w[lane];
                auto& word=ring[i%4];
                if(i>=4) {
                    auto last=ring[(i+3)%4];
                    word=_mm_sha256msg1_epu32(word,ring[(i+1)%4]);
                    word=_mm_add_epi32(word,_mm_alignr_epi8(last,ring[(i+2)%4],4));
                    word=_mm_sha256msg2_epu32(word,last);
                }
                auto wk=_mm_add_epi32(word,_mm_loadu_si128((const __m128i*)&K[4*i]));
                c[lane]=(pass==0 && i==0) ? cached : _mm_sha256rnds2_epu32(c[lane],a[lane],wk);
                // H after round 64 equals F after 62, already in the low lane of c.
                if(pass==1 && i==15) continue;
                a[lane]=_mm_sha256rnds2_epu32(a[lane],c[lane],_mm_shuffle_epi32(wk,0x0e));
            }
        }
        for(int lane=0;lane<lanes;++lane) {
            auto x=_mm_add_epi32(a[lane],abef);
            auto y=_mm_add_epi32(c[lane],cdgh);
            if(pass) high[lane]=_mm_cvtsi128_si32(y);
            else {
                x=_mm_shuffle_epi32(x,0x1b);
                y=_mm_shuffle_epi32(y,0x1b);
                w[lane][0]=_mm_unpacklo_epi64(x,y);
                w[lane][1]=_mm_unpackhi_epi64(x,y);
                w[lane][2]=_mm_set_epi32(0,0,0,0x80000000);
                w[lane][3]=_mm_set_epi32(256,0,0,0);
            }
        }
    }
    return high;
}

#endif
SHA_TARGET
void scanRange(State mid,Word start,int id,int workers,Word count,std::vector<Word>& hits) {
    constexpr State target{0,0xffff0000};
    auto cached=firstTwo(mid);
#ifdef MINER_ASM
    const Word offset=lanes*id;
    if(offset>=count) return;
    const Word stride=lanes*workers;
    auto scan=makeScan(mid,cached,stride,1+(count-1-offset)/stride);
    Word nonce=start+offset;
    while(scan.remaining) {
        const Word before=scan.remaining;
        auto high=std::bit_cast<std::array<Word,2>>(sha_pair(nonce,&scan,K));
        nonce+=(before-scan.remaining-1)*stride;
        for(Word lane=0;lane<2;++lane)
            if(high[lane]==0 && display(hash(scalar,mid,nonce+lane))<=target)
                hits.push_back(nonce+lane);
        nonce+=stride;
    }
#else
    for(Word i=lanes*id;i<count;i+=lanes*workers) {
        Word nonce=start+i;
        auto high=batchFilter(mid,nonce,cached);
        for(int lane=0;lane<lanes;++lane)
            if(high[lane]==0 && display(hash(scalar,mid,nonce+lane))<=target)
                hits.push_back(nonce+lane);
    }
#endif
}

SHA_TARGET
void scanBatches(State mid,int id,int workers,Word count,std::vector<Word>& hits) {
    scanRange(mid,genesis-count/2,id,workers,count,hits);
}

#ifdef MINER_COMBINED
extern "C" int check_cpu_kernel() {
    if(!hasSha()) return 0;
    auto mid=scalar(initial,first);
    verifyRange(mid);
    for(Word lane=0;lane<2;++lane) {
        std::vector<Word> hits;
        scanRange(mid,genesis-42-lane,0,1,64,hits);
        if(hits.size()!=1 || hits[0]!=genesis) return 0;
    }
    return 1;
}

// The caller independently verifies that these fixed CPU ranges have no hits.
extern "C" int scan_cpu_chunk(Word start,Word count) {
    if(!count || count%2 || uint64_t(start)+count > (1ull<<32)) return -1;
    static const auto mid=scalar(initial,first);
    std::vector<Word> hits;
    scanRange(mid,start,0,1,count,hits);
    return hits.empty() ? 0 : 1;
}
#endif

void benchmark(Compress compress,int workers,bool batched=false,const std::vector<int>& cpus={}) {
    const Word count=workers==1 ? 12000000 : 240000000;
    constexpr State target{0,0xffff0000};
    auto mid=compress(initial,first);
    constexpr State expected{0,0x0019d668,0x9c085ae1,0x65831e93,
                             0x4ff763ae,0x46a2a6c1,0x72b3f1b6,0x0a8ce26f};
    if(display(hash(compress,mid,genesis))!=expected) std::abort();
    if(batched) {
#ifdef MINER_ASM
        verifyRange(mid);
#endif
        for(Word i=0;i<1024;++i) {
            Word nonce=i*2654435761u;
            auto high=batchFilter(mid,nonce,firstTwo(mid));
            for(int lane=0;lane<lanes;++lane)
                if(high[lane]!=hash(scalar,mid,nonce+lane)[7]) std::abort();
        }
    }
    std::vector<std::vector<Word>> hits(workers);
    std::vector<std::thread> threads;
    auto start=std::chrono::steady_clock::now();
    for(int id=0;id<workers;++id) threads.emplace_back([&,id] {
        if(!cpus.empty()) pinWorker(cpus[id]);
        if(batched) {
            scanBatches(mid,id,workers,count,hits[id]);
            return;
        }
        for(Word i=id;i<count;i+=workers) {
            Word nonce=genesis-count/2+i;
            auto digest=hash(compress,mid,nonce);
            if(digest[7]==0 && display(digest)<=target) hits[id].push_back(nonce);
        }
    });
    for(auto& thread:threads) thread.join();
    std::chrono::duration<double> elapsed=std::chrono::steady_clock::now()-start;
    bool found=false;
    for(auto& group:hits) for(auto nonce:group) {
        std::cout<<"nonce "<<nonce<<" ";
        found |= nonce==genesis;
    }
    if(!found) std::abort();
    std::string method=batched ? std::to_string(lanes)+"-way" :
                                      (compress==scalar ? "scalar" : "SHA-NI");
#ifdef MINER_ASM
    if(batched) method="assembly";
#endif
    std::printf("%s %2d workers %.4f s %.2f MH/s\n",
        method.c_str(),workers,elapsed.count(),count/elapsed.count()/1e6);
}

// Independent chains isolate round throughput from message scheduling.
SHA_TARGET
Word roundProbe(Word seed) {
    __m128i chain[8];
    for(int i=0;i<8;++i) chain[i]=_mm_set1_epi32(seed+i);
    auto fixed=_mm_set1_epi32(0x12345678);
    for(int step=0;step<50000000;++step) {
        #pragma GCC unroll 8
        for(auto& value:chain)
            value=_mm_sha256rnds2_epu32(value,fixed,fixed);
    }
    Word checksum=0;
    for(auto value:chain) checksum^=_mm_cvtsi128_si32(value);
    return checksum;
}

void measureRounds(int workers) {
    std::vector<Word> results(workers);
    std::vector<std::thread> threads;
    auto start=std::chrono::steady_clock::now();
    for(int i=0;i<workers;++i)
        threads.emplace_back([&,i]{ results[i]=roundProbe(i*17); });
    for(auto& thread:threads) thread.join();
    std::chrono::duration<double> elapsed=std::chrono::steady_clock::now()-start;
    Word checksum=0;
    for(auto value:results) checksum^=value;
    std::printf("%.3f billion SHA256RNDS2/s, checksum %08x\n",
                workers*0.4/elapsed.count(),checksum);
}

int main(int argc,char** argv) {
    if(argc>1) {
        if(!hasSha()) return 1;
        int workers=std::stoi(argv[1]);
        if(workers<1 || workers>256) return 1;
        bool probe=argc==3 && std::string_view(argv[2])=="rounds";
        if(argc>3) return 1;
        std::vector<int> cpus;
        if(argc==3 && !probe) cpus=parsePlacement(argv[2],workers);
        std::cout<<"Placement "<<(cpus.empty() ? "automatic" : argv[2])<<"\n";
        for(int trial=0;trial<3;++trial) {
            if(probe) measureRounds(workers);
            else benchmark(accelerated,workers,true,cpus);
        }
        return 0;
    }
    benchmark(scalar,1);
    if(hasSha())
        for(int trial=0;trial<3;++trial)
            for(int workers:{1,6,12,24}) {
                benchmark(accelerated,workers);
                benchmark(accelerated,workers,true);
            }
}
