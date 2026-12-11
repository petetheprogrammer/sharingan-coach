"""Call the Coach's local Poker-Calculations decision engine."""

import json
from pathlib import Path
import subprocess

from bridge import LocalServiceError


ROOT = Path(__file__).resolve().parent
RUNTIME = ROOT / "dependencies" / "poker-calculations" / "node.exe"
WORKER = ROOT / "poker_calculations.cjs"


def decide(state, visible_call, visible_raise=None):
    if not RUNTIME.is_file():
        raise LocalServiceError("The local Poker-Calculations runtime is missing.")
    try:
        completed = subprocess.run(
            [str(RUNTIME), str(WORKER)], input=json.dumps(state), encoding="utf-8",
            capture_output=True, check=True, timeout=5, creationflags=subprocess.CREATE_NO_WINDOW,
        )
        result = json.loads(completed.stdout)
        if not isinstance(result, dict) or result.get("error"):
            raise ValueError("Poker-Calculations rejected the snapshot.")
        decision = result["decision"]
        legal = result["legalActions"]
        actor = state["actingIndex"]
        call = min(legal["toCall"], state["players"][actor]["stack"])
        if legal["actingIndex"] != actor or call != visible_call:
            raise ValueError("The legal moves did not match the Rebet controls.")
        verb = decision["action"]
        action = {"type": verb}
        if verb == "raise":
            if visible_raise is False or not legal["canRaise"] or type(decision["raiseBy"]) is not int:
                raise ValueError("The raise amount could not be verified.")
            target = state["currentBet"] + decision["raiseBy"]
            if not legal["minRaiseTo"] <= target <= legal["maxRaiseTo"]:
                raise ValueError("The raise was outside the legal range.")
            action["to"] = target
        elif verb == "call" and legal["canCall"] and visible_call > 0:
            action["added"] = visible_call
        elif verb == "check" and legal["canCheck"] and visible_call == 0:
            pass
        elif verb == "fold" and legal["canFold"] and visible_call > 0:
            pass
        else:
            raise ValueError("The recommendation was not legal.")
    except (OSError, subprocess.SubprocessError, KeyError, TypeError, ValueError):
        raise LocalServiceError("Poker-Calculations needs a verified Rebet betting state.") from None

    return {
        "action": action, "source": "poker_calculations", "street": state["phase"],
        "legal": {"check": legal["canCheck"]}, "dealt_in": len(state["players"]),
    }
