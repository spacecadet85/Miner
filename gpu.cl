// Genesis header. Host supplies K and IV from miner.cpp at compile time.
#define R(x,n) rotate((x),(uint)(32-(n)))
#define S0(x) (R(x,7)^R(x,18)^((x)>>3))
#define S1(x) (R(x,17)^R(x,19)^((x)>>10))
#define A(x) (R(x,2)^R(x,13)^R(x,22))
#define E(x) (R(x,6)^R(x,11)^R(x,25))

__constant uint mid[8]={0xbc909a33,0x6358bff0,0x90ccac7d,0x1e59caa8,
                        0xc3c8d8e9,0x4f0103c8,0x96b18736,0x4719f91b};

inline void compress(uint *w, __constant uint *s, uint *out, int rounds) {
    uint a=s[0],b=s[1],c=s[2],d=s[3],e=s[4],f=s[5],g=s[6],h=s[7];
#define ROUND(i) do { \
        int j=i&15; \
        if(i>=16) \
            w[j]+=S0(w[(i+1)&15])+w[(i+9)&15]+S1(w[(i+14)&15]); \
        uint t=h+E(e)+bitselect(g,f,e)+K[i]+w[j]; \
        uint u=A(a)+bitselect(a,b,a^c); \
        h=g; g=f; f=e; e=d+t; \
        d=c; c=b; b=a; a=t+u; \
    } while(0)
    /* EXPAND_ROUNDS */
#undef ROUND
    out[0]=a+s[0]; out[1]=b+s[1]; out[2]=c+s[2]; out[3]=d+s[3];
    out[4]=e+s[4]; out[5]=f+s[5]; out[6]=g+s[6]; out[7]=h+s[7];
    // E after 61 rounds shifts into H after 64.
    if(rounds==61) out[7]=e+s[7];
}

inline void digest(uint nonce,uint *out,int rounds) {
    uint swapped=as_uint(as_uchar4(nonce).wzyx);
    uint w[16]={0x4b1e5e4a,0x29ab5f49,0xffff001d,swapped,0x80000000,
                0,0,0,0,0,0,0,0,0,0,640};
    uint second[16]={0};
    compress(w,mid,second,64);
    second[8]=0x80000000;
    second[15]=256;
    compress(second,IV,out,rounds);
}

__kernel void verify(uint start,__global uint *output) {
    uint i=get_global_id(0), full[8],fast[8];
    digest(start+i,full,64);
    digest(start+i,fast,61);
    for(int j=0;j<8;j++) output[9*i+j]=full[j];
    output[9*i+8]=fast[7];
}

__kernel void scan(uint start,__global uint *hits) {
    uint nonce=start+(uint)get_global_id(0), words[8];
    digest(nonce,words,61);
    if(words[7]==0) {
        uint index=atomic_inc(hits);
        if(index<64) hits[1+index]=nonce;
    }
}
