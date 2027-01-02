# Rules for agents working on this repo

If `private/NEXT.md` exists, read it first: it says what is live, what is half done and the next step. Then `TRACKER_HANDOFF.md`, if it exists. Both are private and never published.

## Working with the user
- Use plain English and short answers. Explain a new concept in a sentence or two.
- Plan first, then wait for a clear OK. Build only what was approved.
- Ask one question at a time. Name a real risk once; the user's decision is final.
- For anything visual, show 2-3 drafts and let the user choose.
- Say what you tested and what only the user can judge. After two failed fixes of the same problem, stop and explain.

## This repo is public
- Only code goes in here, never data. Real data lives in a separate folder outside the repo.
- Never commit passwords, keys, addresses, device names, private files or real screenshots. Tests and screenshots use made-up demo entries.
- Before every push, check everything that will be published, including commit messages and author details. Published history can't be taken back.

## Going live
- The server and the computer with the game always run the same commit: `python3 deploy/release.py COMMIT` updates both together. Going back is the same command with the older commit.
- Nothing live ever runs from this working folder. The sync job and the sync by hand use the released copy, because this folder can hold unfinished work at any moment.
- Before every release, open each page fresh in a browser: no hash, #home, #tasks, #library, #art, #music, #effects, #topic/NUMBER, #ideas, #project and #timeline. Each must show its content and no error.
- Look at a trial of the sync before and after. New tables or fields need a tested way back first.

## Safety
- The tracker must never be reachable from the public internet: no public tunnel, no router port. Only the home network and the private VPN may reach it, and it always needs a password.
- Only serve files from the allowed folders, and refuse requests sent by other websites.
- Before changing anything on the server, say what will change. Leave its other services alone. The user runs commands that need administrator rights.
- In the game's folder, only read. The approved sync is the one exception.

## Data
- The computer with the game owns the files. The tracker owns ratings, comments, tasks, ideas and notes.
- Never delete or overwrite the user's work. Restoring an old version creates a new file.
- A rating belongs to the exact version the user saw. A newer version needs a new review.
- Only the user can rate, approve ideas and sign off milestones. The server refuses these from an agent's key.
- An agent closes a task or phase only with the user's exact words (`--ok`), never with its own. The page shows them as the agent's claim.

## Who does what
- Well-described, low-risk work (layout, styling, simple pages, tests, docs) goes to the `builder` agent as one clear brief: what to change, which files, which tests.
- The main agent does login, file access, sync, moving files, history and restoring itself. It reviews every change by the builder before committing.

## Code
- What someone starts lies in the main folder: `tracker.py`, `sync.py`, `agent.py`, `demo.py`. Services, keys and settings name them, so they stay there. All other Python files are in `game_tracker/`, the page is in `web/`.
- Python standard library, SQLite and plain JavaScript. No framework and no build step.
- Project name, areas and colours come from a settings file. In the page every colour is a named one from the top of `web/style.css`, and it has one meaning. It always comes with a sign or a word.
- People read "SFX". In the code it is `effects`.
