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
}
KEY_NAME = "game-tracker-server"
CONNECT_SECONDS = 4


class Unreachable(Exception):
    """No address of the server answers right now."""


def ssh_options(settings, address):
    options = ["-o", "BatchMode=yes", "-o", "StrictHostKeyChecking=yes", "-o", f"ConnectTimeout={CONNECT_SECONDS}", "-o", "ServerAliveInterval=15"]
    if address:
        options += ["-o", f"HostName={address}"]
    if settings["known_hosts"]:
        options += ["-o", f"UserKnownHostsFile={settings['known_hosts']}", "-o", "GlobalKnownHostsFile=/dev/null",
                    "-o", f"HostKeyAlias={KEY_NAME}", "-o", "UpdateHostKeys=no"]
    return options


def find_way(settings):
    """Returns the ssh command for the first address that answers with the right key, or [] on the same computer."""
    if not settings["host"]:
        return []
    problems = []
    for address in settings["addresses"] or [None]:
        command = ["ssh", *ssh_options(settings, address)]
        try:
            result = subprocess.run([*command, settings["host"], "true"], stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=20)
        except subprocess.TimeoutExpired:
            problems.append(f"{address}: no answer")
            continue
        if result.returncode == 0:
            return command
        problems.append(f"{address}: {(result.stderr.strip().splitlines() or ['no answer'])[-1]}")
    raise Unreachable("; ".join(problems))


def remote_command(way, host, command):
    return [*way, host, shlex.join(command)] if way else command
