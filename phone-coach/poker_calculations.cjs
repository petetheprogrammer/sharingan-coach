"use strict";

const { readFileSync } = require("node:fs");
const poker = require("./dependencies/poker-calculations/node_modules/poker-calculations");

try {
    const state = JSON.parse(readFileSync(0, "utf8"));
    const opponents = state.players.filter(
        (player, index) => index !== state.actingIndex && !player.folded
    ).length;
    const result = poker.decideActionWithDiagnostics(state, {
        monteCarloSimulations: 4096,
        monteCarloVillains: opponents,
        rngSeed: 1,
    }, null, state.players[state.actingIndex].seat);
    process.stdout.write(JSON.stringify(result));
} catch {
    process.stdout.write(JSON.stringify({ error: "Invalid poker state" }));
}
