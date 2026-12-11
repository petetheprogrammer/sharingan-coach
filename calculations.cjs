"use strict";

// One short-lived CPU worker for a batch of scenarios and/or one set of odds.
const poker = require(process.argv[2]);
const { readFileSync } = require("node:fs");
const { cards, states } = JSON.parse(readFileSync(0, "utf8"));

function decision(state) {
    try {
        const opponents = state.players.filter((p, i) => i !== state.actingIndex && !p.folded).length;
        const { decision, legalActions } = poker.decideActionWithDiagnostics(state, {
            monteCarloSimulations: 4096, monteCarloVillains: opponents, rngSeed: 1,
        }, null, state.players[state.actingIndex].seat);
        return { decision, legalActions };
    } catch {
        return null;
    }
}

function drawOuts(hole, board) {
    if (![3, 4].includes(board.length)) return null;
    const seen = [...hole, ...board];
    const rank = cards => poker.evaluateBestHand(cards).rankCategory;
    const made = rank(seen);
    const outs = [];
    for (const r of "23456789TJQKA") {
        for (const suit of "cdhs") {
            const card = r + suit;
            if (seen.includes(card)) continue;
            const next = rank([...seen, card]);
            // Only direct straight, flush, full-house, quads or straight-flush
            // improvements. Ignore outcomes where the board makes that draw alone.
            if (next < 4 || next <= made) continue;
            if (board.length === 4 && rank([...board, card]) >= next) continue;
            outs.push(card);
        }
    }
    return outs;
}

function odds([hole, board]) {
    if (hole.length !== 2 || ![0, 3, 4, 5].includes(board.length)) throw Error("Invalid cards");
    const known = poker.parseCompactCardList([...hole, ...board].join(""), {outFormat:"packed"});
    const deck = Uint8Array.from(Array.from({ length: 52 }, (_, i) => i).filter(i => !known.includes(i)));
    const trials = 8192;
    const hands = new Uint8Array(trials * 8 * 2);
    const boards = new Uint8Array(trials * 8 * 5);
    const runout = new Uint8Array(5);
    runout.set(known.subarray(2));
    const missing = 5 - board.length;
    let seed = 0x4b19ac11;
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
    const strengths = poker.evaluateHandStrengthFastBatch(hands, boards, 5);
    const byCount = Array.from({length: 7}, () => ({win: 0, equity: 0}));
    // Each prefix of the random opponent hands is itself a uniform sample.
    for (let start = 0; start < strengths.length; start += 8) {
        let winners = 1;
        for (let i = 1; i < 8; i++) {
            if (strengths[start + i] > strengths[start]) break;
            if (strengths[start + i] === strengths[start]) winners++;
            if (winners === 1) byCount[i - 1].win++;
            byCount[i - 1].equity += 1 / winners;
        }
    }
    for (const entry of byCount) {
        entry.win /= trials;
        entry.equity /= trials;
    }
    return {byCount, trials, outs: drawOuts(hole, board)};
}

const decisions = states.map(decision);
let stats = null;
if (cards) {
    try { stats = odds(cards); } catch { /* Decisions remain usable if odds are unavailable. */ }
}
process.stdout.write(JSON.stringify({decisions, stats}));
