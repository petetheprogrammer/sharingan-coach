"use strict";
// Deterministic synthetic boards. Only rank evaluation is timed.
const fs = require("node:fs");
const poker = require(process.argv[2] || "poker-calculations");
const {performance} = require("node:perf_hooks");
function batch(hole, board, seed) {
    if (hole.length !== 2 || ![0, 3, 4, 5].includes(board.length)) throw Error("Invalid cards");
    const known = poker.parseCompactCardList([...hole, ...board].join(""), {outFormat:"packed"});
    const deck = Uint8Array.from(Array.from({ length: 52 }, (_, i) => i).filter(i => !known.includes(i)));
    const trials = 8192;
    const hands = new Uint8Array(trials * 8 * 2);
    const boards = new Uint8Array(trials * 8 * 5);
    const runout = new Uint8Array(5);
    runout.set(known.subarray(2));
    const missing = 5 - board.length;

    // Deterministic sampling without replacement within each trial.
    function random() {
        seed ^= seed << 13;
        seed ^= seed >>> 17;
        seed ^= seed << 5;
        return (seed >>> 0) / 4294967296;
    }
    for (let trial = 0; trial < trials; trial++) {
        for (let i = 0; i < missing + 14; i++) {
            const j = i + Math.floor(random() * (deck.length - i));
            const t = deck[j];
            deck[j] = deck[i];
            deck[i] = t;
        }
        runout.set(deck.subarray(0, missing), board.length);
        const start = 8 * trial;
        hands[start * 2] = known[0];
        hands[start * 2 + 1] = known[1];
        hands.set(deck.subarray(missing, missing + 14), start * 2 + 2);
        for (let i = 0; i < 8; i++) boards.set(runout, (start + i) * 5);
    }
    return {hands, boards};
}

const examples = ["4d9hQs", "", "8h8cJhQd", "8h8cJhQd2h", "9cTcJcQcKc",
                  "3s3h3d3cQs", "2d3c4h5s6d", "AcAhKcKs2h"];
const fd = fs.openSync("simulated.bin", "wx");
try {
    for (const [i, example] of examples.entries()) {
        const {hands, boards} = batch(["As", "Kd"], example.match(/../g) || [], 0x4b19ac11 + i);
        const ms = [];
        let ranks;
        for (let j = 0; j < 7; ++j) {
            const start = performance.now();
            ranks = poker.evaluateHandStrengthFastBatch(hands, boards, 5);
            ms.push(performance.now() - start);
        }
        for (const a of [hands, boards, Uint32Array.from(ranks)]) {
            fs.writeFileSync(fd, Buffer.from(a.buffer, a.byteOffset, a.byteLength));
        }
        console.log("Reference", i + 1, ms.sort((a, b) => a - b)[3].toFixed(3), "ms");
    }
} finally {
    fs.closeSync(fd);
}
