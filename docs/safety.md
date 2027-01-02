# What is protected, and what isn't

**Never make the tracker reachable from the internet.** No router port, no public tunnel. It is made for your home network or a private VPN. It has no HTTPS of its own.

## The demo

It has no password, so it only answers the computer it runs on:

- It listens on `127.0.0.1` only, whatever the settings say.
- It refuses every other address, and requests that carry the usual marks of a tunnel or another server.
- **It can't recognise every tunnel.** One that adds no mark and changes the address looks like you. Don't point a tunnel at it.
- "No password" exists only in `demo.py`. It can't be switched on for the real tracker.

## The real tracker

- It needs a password before it starts. After five wrong ones from one address, that address waits 15 minutes.
- Only networks in `networks` get an answer, and only under the names in `hosts`.
- The server itself gets no answer, because a public tunnel on it would come from there. `allow_this_computer` changes that. Only use it on a computer without tunnels.
- Other websites can't send anything to it, even if you are logged in.
- It only shows files from the folders for art, songs and sound effects.

## Your files

- The sync only reads in your game's folder, with two exceptions: it moves art that you approved or took back, and writes its own small files (`feedback.json` and the status file). It never overwrites a picture.
- It stops if a folder is missing, suddenly empty or much smaller, and the page shows why.
- It never copies files named `.env`, `*.key`, `*.pem` or `mcp.json`.
- Small files go into a history on the server, replaced songs and films into a folder by date.

## Agents

- Their key can only run the agents' command. They can't approve, rate or call a mark fixed.
- An agent that works on your computer can do everything you can do there. The tracker can't protect you from that.

Found a hole? Use "Report a vulnerability" under the Security tab on GitHub, so that only I see it. If that button isn't there, open an issue without the details.
