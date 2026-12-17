// System V AMD64: edi = first nonce, rsi = ScanState, rdx = constants.
// Process at least one pair. Stop on either zero H word or exhaustion.
// Return both raw H words and update the remaining pair count.
.intel_syntax noprefix
// Keep RIP-relative constants in the same section for relocation-free COFF export.
.text
.p2align 4
tail:   .long 0x4b1e5e4a,0x29ab5f49,0xffff001d,0
pad:    .long 0x80000000,0,0,0
len80:  .long 0,0,0,640
len32:  .long 0,0,0,256
abef:   .long 0x9b05688c,0x510e527f,0xbb67ae85,0x6a09e667
cdgh:   .long 0x5be0cd19,0x1f83d9ab,0xa54ff53a,0x3c6ef372

.text
// Rotate schedule register names at assembly time. The oldest vector
// becomes the next four words. Both lanes share one constant load.
.macro group a,b,c,d,e,f,g,h
    .if round_pos >= 64
        movdqa xmm13,\d
        movdqa xmm14,\h
#ifndef EARLY_SCHEDULE
        sha256msg1 \a,\b
        sha256msg1 \e,\f
#endif
        palignr xmm13,\c,4
        palignr xmm14,\g,4
        paddd \a,xmm13
        paddd \e,xmm14
        sha256msg2 \a,\d
        sha256msg2 \e,\h
    .endif
#ifdef EARLY_SCHEDULE
    // After the last alignment use, prepare the words needed two groups ahead.
    .if round_pos >= 32 && round_pos < 224
        sha256msg1 \c,\d
        sha256msg1 \g,\h
    .endif
#endif
    movdqu xmm0,[rdx+round_pos]
    movdqa xmm15,xmm0
    paddd xmm0,\a
    paddd xmm15,\e
    .if outer || round_pos
        sha256rnds2 xmm2,xmm1,xmm0
    .endif
    pshufd xmm13,xmm0,0x0e
    movdqa xmm0,xmm15
    .if outer || round_pos
        sha256rnds2 xmm4,xmm3,xmm0
    .endif
    // F after 62 rounds becomes H after 64.
    .if !outer || round_pos != 240
        movdqa xmm0,xmm13
        sha256rnds2 xmm1,xmm2,xmm0
        pshufd xmm0,xmm15,0x0e
        sha256rnds2 xmm3,xmm4,xmm0
    .endif
    .set round_pos,round_pos+16
.endm

.macro compress final
    .set outer,\final
    .set round_pos,0
    .rept 4
        group xmm5,xmm6,xmm7,xmm8,xmm9,xmm10,xmm11,xmm12
        group xmm6,xmm7,xmm8,xmm5,xmm10,xmm11,xmm12,xmm9
        group xmm7,xmm8,xmm5,xmm6,xmm11,xmm12,xmm9,xmm10
        group xmm8,xmm5,xmm6,xmm7,xmm12,xmm9,xmm10,xmm11
    .endr
.endm

.globl sha_pair
.type sha_pair,@function
.p2align 5
sha_pair:
    mov ecx,[rsi+48]
    mov r8d,[rsi+52]
    mov r9d,edi
#ifdef ALIGN_LOOP
.p2align 6
#endif
.Lpair:
    mov edi,r9d
    movdqa xmm0,[rsi+32]
    movdqa xmm1,[rsi]
    movdqa xmm3,xmm1
    movdqa xmm2,xmm0
    movdqa xmm4,xmm0
    lea eax,[rdi+1]
    bswap edi
    bswap eax
    movd xmm5,edi
    movd xmm9,eax
    pslldq xmm5,12
    pslldq xmm9,12
    por xmm5,[rip+tail]
    por xmm9,[rip+tail]
    movdqa xmm6,[rip+pad]
    movdqa xmm10,xmm6
    pxor xmm7,xmm7
    pxor xmm11,xmm11
    movdqa xmm8,[rip+len80]
    movdqa xmm12,xmm8
    compress 0

    // Feed forward and transpose ABEF/CDGH into digest order.
    paddd xmm1,[rsi]
    paddd xmm2,[rsi+16]
    paddd xmm3,[rsi]
    paddd xmm4,[rsi+16]
    pshufd xmm5,xmm1,0x1b
    pshufd xmm2,xmm2,0x1b
    pshufd xmm9,xmm3,0x1b
    pshufd xmm4,xmm4,0x1b
    movdqa xmm6,xmm5
    movdqa xmm10,xmm9
    punpcklqdq xmm5,xmm2
    punpckhqdq xmm6,xmm2
    punpcklqdq xmm9,xmm4
    punpckhqdq xmm10,xmm4
    movdqa xmm7,[rip+pad]
    movdqa xmm11,xmm7
    movdqa xmm8,[rip+len32]
    movdqa xmm12,xmm8
    movdqa xmm1,[rip+abef]
    movdqa xmm3,xmm1
    movdqa xmm2,[rip+cdgh]
    movdqa xmm4,xmm2
    compress 1
    punpckldq xmm2,xmm4
    movd xmm0,DWORD PTR [rip+cdgh]
    pshufd xmm0,xmm0,0
    paddd xmm2,xmm0
    movq rax,xmm2
    dec r8d
    jz .Ldone
    test eax,eax
    jz .Ldone
    mov r10,rax
    shr r10,32
    jz .Ldone
    add r9d,ecx
    jmp .Lpair
.Ldone:
    mov [rsi+52],r8d
    ret
.size sha_pair,.-sha_pair
.section .note.GNU-stack,"",@progbits
