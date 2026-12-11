# Seven-card Hold'em evaluator

This standalone C++20 experiment compares ranking speed against the native evaluator in `poker-calculations` 4.2.0. It uses eight synthetic batches of 65,536 hands. The app still uses the original calculator.

Use a fresh working directory in an x64 Visual Studio Developer Command Prompt on an AVX2-capable Windows PC. Install Node.js 24 and the C++ build tools first. From the root of this checkout, run

```bat
mkdir benchmark\work
cd benchmark\work
npm install --no-save --ignore-scripts poker-calculations@4.2.0
node ..\fixtures.cjs "%CD%\node_modules\poker-calculations"
cl /nologo /std:c++20 /O2 /EHsc /arch:AVX2 ..\evaluate.cpp
evaluate.exe
```

The generator writes a fresh `simulated.bin` and refuses to overwrite an existing file. Run it in an empty directory. Each batch contains packed hole cards, community cards and reference scores. Use only the generated fixtures. The evaluator expects seven distinct cards per hand and little-endian 32-bit scores.

Both timings exclude shuffling, file I/O and result checks. The reference time includes the Node binding. The C++ time measures the in-memory loop. The benchmark checks exact scores before and after timing and exits with a nonzero code on mismatch. Passing these samples does not establish correctness for every deal or measure full application latency.
