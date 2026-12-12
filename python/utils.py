# Shared helper functions
# Imports nothing from the project except variables.py, so any module can import it
# without the two-way imports that general.py would cause.
import os
import json
import glob
import shutil
import subprocess
import sysconfig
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

def pip_to_shared(packages, modules, path=None):
	"""pip install packages into the user's venv (as the user, so the venv stays theirs), then copy
	the named modules and their *-info folders to /usr/local/lib/pythonX.Y/dist-packages, where
	python3 finds them on every node (/usr/local is shared over NFS). Return (ok, message)."""
	venv = Path(pvar.usrpath) / ".venv"
	pip = venv / "bin" / "pip"
	if not pip.exists():
		return False, f"Python virtual environment {venv} not found"
	cmd = ["sudo", "-u", pvar.usrname, "env"] + ([f"PATH={path}"] if path else [])
	# --ignore-installed: install into the venv even if a shared copy is already visible there
	cmd += [str(pip), "install", "--ignore-installed"] + packages
	print("> " + " ".join(cmd))
	if subprocess.run(cmd).returncode != 0:
		return False, "pip install failed"
	pyver = sysconfig.get_python_version()
	src = venv / "lib" / f"python{pyver}" / "site-packages"
	dest = Path("/usr/local/lib") / f"python{pyver}" / "dist-packages"
	dest.mkdir(parents=True, exist_ok=True)
	items = []
	for mod in modules:
		if not (src / mod).is_dir():
			return False, f"{mod} not found in {src}"
		items.append(src / mod)
	# Install records (*.dist-info) are named after the pip package, which can differ
	# from the module name (pyusb installs module usb), so match both
	for name in set(modules) | {p.replace("-", "_") for p in packages}:
		items += [Path(p) for p in glob.glob(str(src / f"{name}-*-info"))]
	for item in dict.fromkeys(items): # Each once, in order
		shutil.rmtree(dest / item.name, ignore_errors=True)
		shutil.copytree(item, dest / item.name)
	return True, f"shared in {dest}"
