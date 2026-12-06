# Shared helper functions
# Imports nothing from the project except variables.py, so any module can import it
# without the two-way imports that general.py would cause.
import os
import json
import subprocess
from pathlib import Path
import python.variables as pvar

def confirm(prompt):
	"""Ask a Y/N question, return True for Y."""
	return input(f"{prompt} (Y/N): ").strip().lower() == "y"

def select_item(items, title):
	"""Show a numbered list, return the chosen item or None."""
	if not items:
		input(f"No {title} available, press enter to continue")
		return None
	for i, item in enumerate(items, 1):
		print(f"{i})\t{item}".expandtabs(4))
	sel = input(f"Select {title}: ")
	if sel.isdigit() and 1 <= int(sel) <= len(items):
		return items[int(sel) - 1]
	input("Invalid selection, press enter to continue")
	return None

def list_disks():
	"""Return (free, mounted) lists of whole disks from lsblk, as dicts with
	name (full /dev path), size, model, tran. A disk is 'mounted' if it or any
	partition on it is mounted (this keeps the system disk out of selection lists)."""
	out = subprocess.run(["lsblk", "-J", "-p", "-o", "NAME,TYPE,SIZE,MODEL,TRAN,MOUNTPOINTS"],
		capture_output=True, text=True).stdout
	def mounted(dev):
		if any(m for m in (dev.get("mountpoints") or []) if m):
			return True
		return any(mounted(c) for c in dev.get("children", []))
	free, used = [], []
	for dev in json.loads(out)["blockdevices"]:
		if dev["type"] != "disk" or os.path.basename(dev["name"]).startswith(("zram", "loop", "ram")):
			continue
		(used if mounted(dev) else free).append(dev)
	return free, used

def repo_dir():
	"""Local copy of the setup repo: <gitlocaldir>/<gitrepo> from custom.conf."""
	return Path(pvar.arrconf["gitlocaldir"].strip()) / pvar.arrconf["gitrepo"].strip()
