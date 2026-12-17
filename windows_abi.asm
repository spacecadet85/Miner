; Adapt the Windows x64 ABI to the shared leaf kernel.
EXTERN sha_pair_sysv:PROC
.code
sha_pair PROC FRAME
    push rdi
    .pushreg rdi
    push rsi
    .pushreg rsi
    sub rsp,168
    .allocstack 168
    movdqa [rsp+0],xmm6
    .savexmm128 xmm6,0
    movdqa [rsp+16],xmm7
    .savexmm128 xmm7,16
    movdqa [rsp+32],xmm8
    .savexmm128 xmm8,32
    movdqa [rsp+48],xmm9
    .savexmm128 xmm9,48
    movdqa [rsp+64],xmm10
    .savexmm128 xmm10,64
    movdqa [rsp+80],xmm11
    .savexmm128 xmm11,80
    movdqa [rsp+96],xmm12
    .savexmm128 xmm12,96
    movdqa [rsp+112],xmm13
    .savexmm128 xmm13,112
    movdqa [rsp+128],xmm14
    .savexmm128 xmm14,128
    movdqa [rsp+144],xmm15
    .savexmm128 xmm15,144
    .endprolog
    mov edi,ecx
    mov rsi,rdx
    mov rdx,r8
    call sha_pair_sysv
    movdqa xmm6,[rsp+0]
    movdqa xmm7,[rsp+16]
    movdqa xmm8,[rsp+32]
    movdqa xmm9,[rsp+48]
    movdqa xmm10,[rsp+64]
    movdqa xmm11,[rsp+80]
    movdqa xmm12,[rsp+96]
    movdqa xmm13,[rsp+112]
    movdqa xmm14,[rsp+128]
    movdqa xmm15,[rsp+144]
    add rsp,168
    pop rsi
    pop rdi
    ret
sha_pair ENDP
END