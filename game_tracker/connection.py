"""Finds the way from the computer with the game to the server: the home address first, then the one for away.

Used by everything that talks to the server. Another network can have a different device at the same address,
so every address must show the server's known key. An unknown key is never accepted.
"""

import shlex
import subprocess

DEFAULTS = {
    "host": "",  # The name in ~/.ssh/config or user@address. Empty: the tracker runs on this computer
    "addresses": [],  # Tried in this order. Empty: only what host means
    "known_hosts": "",  # A file with the key of the server, under the name KEY_NAME
    "user": "",  # The name on the server, only needed for the agents' key
    "agent_key": "",  # The key that can do nothing but `tracker.py agent`
}
KEY_NAME = "game-tracker-server"
CONNECT_SECONDS = 4


class Unreachable(Exception):
    """No address of the server answers right now."""


def ssh_options(settings, address, identity=""):
    options = ["-o", "BatchMode=yes", "-o", "StrictHostKeyChecking=yes", "-o", f"ConnectTimeout={CONNECT_SECONDS}", "-o", "ServerAliveInterval=15"]
    if address:
        options += ["-o", f"HostName={address}"]
    if settings["known_hosts"]:
        options += ["-o", f"UserKnownHostsFile={settings['known_hosts']}", "-o", "GlobalKnownHostsFile=/dev/null",
                    "-o", f"HostKeyAlias={KEY_NAME}", "-o", "UpdateHostKeys=no"]
    if identity:
        # Only this key. With the usual settings ssh would go on to his own key, which can do everything.
        options = ["-F", "/dev/null", "-i", identity, "-o", "IdentitiesOnly=yes", "-o", "IdentityAgent=none", "-o", f"User={settings['user']}", *options]
    return options


def find_way(settings, identity="", probe="true"):
    """Returns the ssh command for the first address that answers with the right key, or [] on the same computer.
    probe: a command that always works. The agents' key doesn't know "true"."""
    if not settings["host"]:
        return []
    problems = []
    for address in settings["addresses"] or [None]:
        command = ["ssh", *ssh_options(settings, address, identity)]
        try:
            result = subprocess.run([*command, "--", settings["host"], probe], stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=20)
        except subprocess.TimeoutExpired:
            problems.append(f"{address}: no answer")
            continue
        if result.returncode == 0:
            return command
        problems.append(f"{address}: {(result.stderr.strip().splitlines() or ['no answer'])[-1]}")
    raise Unreachable("; ".join(problems))


def remote_command(way, host, command):
    # "--": else ssh takes what starts with a dash for an option of its own
    return [*way, "--", host, shlex.join(command)] if way else command
