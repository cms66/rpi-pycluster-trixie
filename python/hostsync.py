#!/usr/bin/env python3
"""Rebuild this node's /etc/hosts from the cluster's master hosts file, and copy the master to
/boot/firmware/hosts.txt (used by setup and copied into new images).

The master is one file on the shared data folder, normally /data/current/hosts.txt, so a change made
once reaches every node. The setup menu runs this on one node, or on every node over SSH:
  sudo python3 hostsync.py [/data/current/hosts.txt]
"""
import ipaddress
import os
import shutil
import socket
import sys
import tempfile
from datetime import datetime

MASTER = "/data/current/hosts.txt"
BOOT_COPY = "/boot/firmware/hosts.txt"

def read_master(path):
	"""Return (entries, problems): entries are (ip, names, line) for each valid line; problems are messages."""
	entries, problems, seen = [], [], {}
	with open(path) as f:
		for n, raw in enumerate(f, 1):
			line = raw.split("#", 1)[0].strip()
			if not line:
				continue
			fields = line.split()
			try:
				ipaddress.ip_address(fields[0])
			except ValueError:
				problems.append(f"line {n}: '{fields[0]}' is not an IP address - skipped")
				continue
			if len(fields) < 2:
				problems.append(f"line {n}: {fields[0]} has no name - skipped")
				continue
			for name in fields[1:]:
				if name in seen and seen[name] != fields[0]:
					problems.append(f"line {n}: {name} is also at {seen[name]} - two addresses for one name")
				seen.setdefault(name, fields[0])
			entries.append((fields[0], fields[1:], raw.rstrip("\n")))
	return entries, problems

def build_hosts(entries, hostname, master):
	"""The new /etc/hosts: standard local lines, this node's name, then the cluster nodes."""
	lines = [
		"127.0.0.1\tlocalhost",
		"::1\t\tlocalhost ip6-localhost ip6-loopback",
		"ff02::1\t\tip6-allnodes",
		"ff02::2\t\tip6-allrouters",
		"",
		f"127.0.1.1\t{hostname}",
		f"# Local nodes - from {master}, written by the setup menu {datetime.now():%Y-%m-%d %H:%M}",
		"# Edit the master file, not this one: it is rebuilt from the master",
	]
	lines += [raw for _, _, raw in entries]
	return "\n".join(lines) + "\n"

def sync(master=MASTER):
	"""Rebuild /etc/hosts and the boot copy from the master. Return (ok, message)."""
	hostname = socket.gethostname()
	if not os.path.isfile(master):
		return False, f"{hostname}: master {master} not found (is /data/current mounted?)"
	entries, problems = read_master(master)
	if not entries:
		return False, f"{hostname}: no valid entries in {master}, /etc/hosts not changed"
	text = build_hosts(entries, hostname, master)
	# Write next to /etc/hosts, then swap it in, so a failure never leaves a half-written file
	fd, tmp = tempfile.mkstemp(dir="/etc", prefix=".hosts-")
	with os.fdopen(fd, "w") as f:
		f.write(text)
	os.chmod(tmp, 0o644)
	os.replace(tmp, "/etc/hosts")
	boot = ""
	if os.path.isdir(os.path.dirname(BOOT_COPY)):
		try:
			shutil.copyfile(master, BOOT_COPY)
			boot = f", {BOOT_COPY} updated"
		except OSError as e:
			boot = f", {BOOT_COPY} NOT updated ({e})"
	msg = f"{hostname}: /etc/hosts rebuilt with {len(entries)} node(s){boot}"
	if problems:
		msg += "\n" + "\n".join(f"  {hostname}: {p}" for p in problems)
	return True, msg

if __name__ == "__main__":
	if os.geteuid() != 0:
		print("Run with sudo: it rewrites /etc/hosts")
		sys.exit(1)
	ok, msg = sync(sys.argv[1] if len(sys.argv) > 1 else MASTER)
	print(msg)
	sys.exit(0 if ok else 1)
