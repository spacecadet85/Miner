# Run in an x64 Visual Studio Developer PowerShell.
param([string]$Project='\\wsl.localhost\Ubuntu\home\keith\Miner')
$ErrorActionPreference='Stop'
$d=$Project
$prefix='\\wsl.localhost\Ubuntu'
if(!$d.StartsWith($prefix+'\')){throw 'Use the Ubuntu UNC project path'}
$source=$d.Substring($prefix.Length).Replace('\','/')
$out=Join-Path $env:TEMP 'miner-kernel.obj'
$linuxOut=(wsl.exe -d Ubuntu -- wslpath -u ($out.Replace('\','/'))).Trim()
wsl.exe -d Ubuntu --cd $source -- gcc -c -Dsha_pair=sha_pair_sysv sha_pair.S -o /tmp/miner-kernel.o
if($LASTEXITCODE){throw 'Assembly failed'}
wsl.exe -d Ubuntu -- objcopy -j .text -O pe-x86-64 /tmp/miner-kernel.o $linuxOut
if($LASTEXITCODE){throw 'COFF conversion failed'}
ml64 /nologo /c "/Fo$env:TEMP\miner-abi.obj" "$d\windows_abi.asm"
if($LASTEXITCODE){throw 'Wrapper failed'}
cl /nologo /O2 /EHsc /std:c++20 /DMINER_ASM "/Fo$env:TEMP\miner-asm.obj" "/Fe$env:TEMP\miner-asm.exe" "$d\miner.cpp" "$env:TEMP\miner-abi.obj" $out
if($LASTEXITCODE){throw 'Link failed'}