# Sharingan Coach

A Windows desktop app for reviewing Texas Hold'em hands, following a mirrored table and practicing decisions. The live preview uses PySide6. The table reader combines local OCR, OpenCV card templates and betting history. Seven- and eight-seat decisions use Poker-Calculations. Smaller tables normally use a local SHARINGAN-2 service.

## Source and setup

The desktop code is at the repository root. [Backend sources](phone-coach/) implement the local readers, history and service clients. The [standalone C++ benchmark](benchmark/) uses generated hands and can run independently of the desktop app.

This is a source distribution. Model files, third-party runtimes, private phone settings and real hand data are excluded. All stored card templates are grayscale rank and suit masks. The example hand is synthetic.

### Windows setup

1. Use 64-bit Python 3.12. The installer expects the standard per-user Python installation. Run `python -m pip install -r requirements.txt` with that interpreter.
2. Use `%LOCALAPPDATA%\PokerSharingan` as the application directory. For a fresh setup, copy the `phone-coach` directory, `example-hand.json` and `Start-SHARINGAN-2.ps1` into it. Create a `logs` subdirectory. If you already have a backend, check compatibility before replacing any local files.
3. From that application directory run `python -m pip install --target phone-coach\dependencies zxing-cpp==3.2.2`. Place a Node.js 24 x64 runtime at `phone-coach\dependencies\poker-calculations\node.exe`. Install the calculator with `npm install --prefix phone-coach\dependencies\poker-calculations --ignore-scripts poker-calculations@4.2.0`.
4. For live mirroring, install and configure PhoneUse for Windows separately. Set `PHONEUSE_ROOT` to its source directory with the Windows OCR environment. The app reads connection settings from PhoneUse at runtime. Never commit that configuration or your token.
5. For local strategy decisions, provide the compatible SHARINGAN-2 server, strategy and buckets listed in [the launcher](Start-SHARINGAN-2.ps1). The optional Poker Now visual reader uses a local llama.cpp server and model files as described in [card_reader.py](phone-coach/card_reader.py). Rebet uses the included templates.
6. Run `.\install.ps1` from the checkout in PowerShell. It installs the Qt runtime and creates a desktop shortcut. Only the interface is updated by this script.

Keep your runtime directory outside the checkout. Live activity, archived hands, images and notes can contain sensitive data. The repository uses an explicit list of tracked source paths to reduce accidental additions.

## Using the coach

- **Live table** connects to PhoneUse on startup. Pause stops capture and saves pending hand activity. Watching continues when switching tabs. Once you see your unlocked iPhone, click **Enable touch** beside the preview. This enables manual input in PhoneUse if needed. Once the button reads **Touch on**, click to tap or drag to swipe. Click **Touch on** again to stop forwarding clicks from Coach. Leaving the tab or losing the input connection also turns off forwarding. PhoneUse keeps its own input switch on until you disable it there. Coach never requests agent control.
- **Preview** uses the full height of the window. Rebet starts at 110% to enlarge the table, trimming a little from the top and bottom. Click **Fit** to see the whole phone. Use **+**, **−** or Ctrl+scroll over the phone to zoom up to 200%. Scroll or drag with the right mouse button to pan locally. F11 toggles full screen. Coach remembers zoom separately for Rebet and other phone screens.
- **History** keeps the 10 most recent saved hands across both Coach shortcuts. **Decisions first** puts hands with recommendations above activity-only hands. Switch to **Newest first** for chronological order. Each new hand replaces the oldest one, even if it has a star or note. Search by cards, actions, dates, player labels or notes. Pick a decision to see the cards known at that point. The timeline image shows the last board captured for the whole hand.
- **Practice saved hands** hides the recorded decision until you choose an action. The score compares the type of action without comparing raise sizes. Strategy percentages describe how often the engine uses each move, not the probability of winning.

On the Rebet portrait table, Coach always reads your cards from the bottom-left seat. It checks ranks, suits and colors on two consecutive frames. Once the board is confirmed, later reads must match those cards in order. Conflicts hide the recommendation until the board matches again or a new hand begins. If stack labels disappear, Coach can still show your visible cards while it waits for enough information to verify the bets. Folded or obscured cards clear the live hand. Check the displayed cards against the phone before relying on a reading.

With a verified Rebet hand and one or two players ahead of you, Coach calculates likely outcomes in the background. It considers folds, calls and checks, plus common bet or raise sizes for the last player before you. The count of ready scenarios appears while you wait. Coach shows a prepared move only after the real turn, cards, betting state and controls match. An unexpected bet or an unfinished calculation takes the normal live path. Only actual decisions enter History. The temporary cache holds up to 12 results and resets on a new deal or a change in confirmed cards.

When Rebet shows a fold with no bet to call, Coach removes that player from the live opponent count and keeps their earlier chips in the pot. It uses the local Poker-Calculations engine for the rest of that hand because Sharingan-2 treats such a fold as a check. If a single frame is unreadable, Coach hides the move until a fresh read confirms the same cards and board on the same deal.

Ctrl+1 opens Live table. Ctrl+2 opens History. Ctrl+F searches History. Escape cancels a touch.

## Live Rebet numbers

- **Win est.** is the estimated chance of winning outright. **Equity** includes a proportional share of ties. Both use 8,192 simulated showdowns against random cards for the verified number of opponents still in the hand. They do not model opponent betting ranges, future folds, rake or side-pot payouts. A dash means the calculation or required information is unavailable.
- **Pot odds** shows the break-even percentage for calling, calculated as the call divided by the pot after the call. Hover for the chip amounts. Coach hides this percentage for possible side pots.
- **Draw outs** counts distinct next cards that improve the current category to a straight, flush, full house, quads or straight flush using a hole card. Hover to see the cards. This excludes pair improvements and backdoor draws. An out can still lose.
- **Read** measures time from receiving a frame to recognizing the table. **Prepared** measures the time to match a saved calculation after verification. **Live** measures a fresh calculation after verification. The display excludes phone transport and painting the window.

Seven- and eight-player scenarios share one short-lived calculation process per batch. Odds run independently so they never hold up the live decision. If a calculation fails temporarily, Coach retries up to twice on fresh frames of the same verified turn.

## Local files

The Rebet reader uses OpenCV and NumPy in the existing Python environment. The bundled rebet-glyphs.npz contains only rank and suit templates derived from local board thumbnails. Run python -B -m unittest check_cards check_precompute check_live check_folds for offline tests of the card reader, folds, background calculations and odds.

The interface runs under the existing Python 3.12 installation. The install script copies the interface to %LOCALAPPDATA%\PokerSharingan\coach-studio. Qt is isolated in studio-runtime. The original phone-coach directory provides the readers and service clients. The app uses the existing logs\previous-hands.sqlite3 archive and stores stars, notes and theme in logs\studio.ini. Studio errors go to logs\studio-errors.log.

To update the installed copy after local edits, close the app and run the install script from the source folder using PowerShell. Run python -B check_studio.py with the original Python installation for local UI and history checks. These use the local solver, a temporary archive, temporary settings and demo hands. If TESTDIR points to a folder, the checks save screenshots there.
