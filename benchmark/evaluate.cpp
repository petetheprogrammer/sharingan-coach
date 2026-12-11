// Standalone benchmark for seven distinct cards, encoded as 4 * rank + suit.
// Compare category and kicker bits with poker-calculations on synthetic deals.
#include <algorithm>
#include <bit>
#include <chrono>
#include <cstdint>
#include <cstdio>
using namespace std;
using U = uint32_t;
using B = uint8_t;
constexpr int N = 8192 * 8;
static U top5[8192], runHigh[8192], high[8192], result[N], referenceRank[N];
static B holes[N * 2], boards[N * 5];
void init()
{
    for (U m = 1; m < 8192; m++)
    {
        U rem = m;
        high[m] = bit_width(m) - 1;
        for (int i = 16; i >= 0 && rem; i -= 4)
        {
            U r = bit_width(rem) - 1;
            top5[m] |= r << i;
            rem ^= 1u << r;
        }
        U r = m & (m >> 1) & (m >> 2) & (m >> 3) & (m >> 4);
        runHigh[m] = r ? bit_width(r) + 3 : ((m & 0x100f) == 0x100f ? 3 : 0);
    }
}
// Each suit is a 13-bit mask. A set bit in each intersection marks a repeated rank.
inline U classify(U s0, U s1, U s2, U s3)
{
    U left = s0 | s1, right = s2 | s3, ranks = left | right;
    U a = s0 & s1, b = s2 & s3;
    U quads = a & b;
    if (quads)
        return 0x7000000u | (high[quads] << 16) | (high[ranks ^ quads] << 12);
    U trips = (a & right) | (b & left), pairs = a | b | (left & right);
    if (trips)
    {
        U t = high[trips], other = pairs ^ (1u << t);
        if (other)
            return 0x6000000u | (t << 16) | (high[other] << 12);
    }
    U flush = popcount(s0) >= 5 ? s0 : popcount(s1) >= 5 ? s1 : popcount(s2) >= 5 ? s2 : popcount(s3) >= 5 ? s3 : 0;
    if (flush)
    {
        U hi = runHigh[flush];
        if (hi)
            return (hi == 12 ? 0x9000000u : 0x8000000u) | (hi << 16);
        return 0x5000000u | top5[flush];
    }
    if (runHigh[ranks])
        return 0x4000000u | (runHigh[ranks] << 16);
    if (trips)
        return 0x3000000u | (high[trips] << 16) | ((top5[ranks ^ trips] >> 4) & 0xff00);
    if (pairs)
    {
        U p = high[pairs], other = pairs ^ (1u << p);
        if (other)
        {
            U q = high[other];
            return 0x2000000u | (p << 16) | (q << 12) | (high[ranks ^ (1u << p) ^ (1u << q)] << 8);
        }
        return 0x1000000u | (p << 16) | ((top5[ranks ^ pairs] >> 4) & 0xfff0);
    }
    return top5[ranks];
}
__declspec(noinline) void evaluate()
{
    for (int i = 0; i < N; i++)
    {
        U suits[4] = {};
        for (int j = 0; j < 5; j++)
        {
            auto c = boards[i * 5 + j];
            suits[c & 3] |= 1u << (c >> 2);
        }
        for (int j = 0; j < 2; j++)
        {
            auto c = holes[i * 2 + j];
            suits[c & 3] |= 1u << (c >> 2);
        }
        result[i] = classify(suits[0], suits[1], suits[2], suits[3]);
    }
}
int main()
{
    init();
    auto file = fopen("simulated.bin", "rb");
    if (!file)
        return 2;
    if (fseek(file, 0, SEEK_END) != 0 || ftell(file) != 8L * N * 11)
        return 3;
    rewind(file);
    int k = 0;
    while (fread(holes, 1, sizeof(holes), file) == sizeof(holes))
    {
        if (fread(boards, 1, sizeof(boards), file) != sizeof(boards) || fread(referenceRank, 4, N, file) != N)
            return 3;
        if (*max_element(holes, holes + 2 * N) >= 52 || *max_element(boards, boards + 5 * N) >= 52)
            return 5;
        evaluate();
        int bad = 0;
        for (int i = 0; i < N; i++)
            if (referenceRank[i] != result[i])
            {
                if (bad++ < 2)
                    printf("diff at %d %x %x\n", i, referenceRank[i], result[i]);
            }
        double times[31];
        for (double &ms : times)
        {
            // Alter input order between runs and check all output outside the clock.
            for (int j = 0; j < 2; j++)
                swap(holes[j], holes[2 + j]);
            for (int j = 0; j < 5; j++)
                swap(boards[j], boards[5 + j]);
            swap(referenceRank[0], referenceRank[1]);
            auto a = chrono::steady_clock::now();
            evaluate();
            ms = chrono::duration<double, milli>(chrono::steady_clock::now() - a).count();
            if (!equal(result, result + N, referenceRank))
                return 4;
        }
        sort(begin(times), end(times));
        printf("set %d rank differences %d / %d, median %.3f ms\n", ++k, bad, N, times[15]);
    }
    fclose(file);
    return k == 8 ? 0 : 6;
}
