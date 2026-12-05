# ZFS setup functions
# Imports
import os
import re
import json
import subprocess

# ashift = log2 of the drive sector size
arr_ashift = [
"12 # 4K sectors - most SSDs, NVMe and modern HDDs (recommended)",
"9 # 512 byte sectors - older HDDs",
"13 # 8K sectors - some SSDs"]

# Pool mode : minimum number of drives
arr_poolmode = {
"stripe": 1, # No redundancy, any drive failure loses the pool
"mirror": 2,
"raidz1": 2,
"raidz2": 3,
"raidz3": 4}

def confirm(prompt):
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

def list_pools():
	out = subprocess.run(["zpool", "list", "-H", "-o", "name"], capture_output=True, text=True).stdout
	return out.split()

def select_pool():
	return select_item(list_pools(), "pool")

def list_importable_pools():
	res = subprocess.run(["zpool", "import"], capture_output=True, text=True)
	return re.findall(r"^\s*pool:\s*(\S+)", res.stdout, re.M)

def list_free_drives():
	"""Return [(by-id path, description)] for whole disks with nothing mounted, one entry per disk."""
	out = subprocess.run(["lsblk", "-J", "-p", "-o", "NAME,TYPE,SIZE,MOUNTPOINTS"], capture_output=True, text=True).stdout
	def mounted(dev):
		if any(m for m in (dev.get("mountpoints") or []) if m):
			return True
		return any(mounted(c) for c in dev.get("children", []))
	disks = {d["name"]: d for d in json.loads(out)["blockdevices"]
		if d["type"] == "disk" and not mounted(d) and not os.path.basename(d["name"]).startswith(("zram", "loop", "ram"))}
	byid = "/dev/disk/by-id"
	found = {}
	for name in sorted(os.listdir(byid)) if os.path.isdir(byid) else []:
		if "-part" in name:
			continue
		dev = os.path.realpath(os.path.join(byid, name))
		if dev not in disks:
			continue
		# Prefer readable names (ata-, nvme-, usb-) over wwn-/eui- ids
		if dev not in found or found[dev].startswith(("wwn-", "eui-", "nvme-eui", "nvme-nvme")):
			found[dev] = name
	return [(f"{byid}/{name}", f"{name} ({os.path.basename(dev)}, {disks[dev]['size']})") for dev, name in found.items()]

def valid_pool_name(name):
	if not re.fullmatch(r"[A-Za-z][A-Za-z0-9_.:-]*", name):
		return False
	return name != "log" and not re.match(r"(mirror|raidz|draid|spare|c[0-9])", name)

def install_zfs_local():
	env = dict(os.environ, DEBIAN_FRONTEND="noninteractive") # Skip the ZFS licence notice dialog
	subprocess.run(["apt-get", "-y", "install", f"linux-headers-{os.uname().release}", "zfs-dkms", "zfsutils-linux"], env=env)
	subprocess.run(["modprobe", "zfs"])
	input("ZFS install done, press enter to continue")

def create_zfs_pool():
	poolname = input("Pool name: ").strip()
	if not valid_pool_name(poolname):
		input("Invalid pool name (start with a letter; letters, digits, _ . : -), press enter to continue")
		return
	if poolname in list_pools():
		input(f"Pool {poolname} already exists, press enter to continue")
		return
	usropt = select_item(arr_ashift, "ashift value")
	if usropt is None:
		return
	ashft = usropt.split("#")[0].strip()
	poolmode = select_item(list(arr_poolmode), "pool mode")
	if poolmode is None:
		return
	# Select drives
	drvlist = []
	while True:
		free = [d for d in list_free_drives() if d[0] not in drvlist]
		drv = select_item([desc for _, desc in free], "drive")
		if drv is None:
			if not drvlist:
				return
			break
		drvlist.append(free[[desc for _, desc in free].index(drv)][0])
		print("Drives = " + " ".join(os.path.basename(d) for d in drvlist))
		if len(free) == 1: # That was the last free drive
			break
		if not confirm("Add another drive?"):
			break
	if len(drvlist) < arr_poolmode[poolmode]:
		input(f"{poolmode} needs at least {arr_poolmode[poolmode]} drives, press enter to continue")
		return
	cmd = ["zpool", "create", "-f", "-o", f"ashift={ashft}"]
	if confirm("Use compression (lz4)?"):
		cmd += ["-O", "compression=lz4"]
	cmd += [poolname] + ([] if poolmode == "stripe" else [poolmode]) + drvlist
	print("Drives: " + ", ".join(os.path.basename(d) for d in drvlist))
	if not confirm(f"Create {poolmode} pool {poolname}? ALL DATA ON THESE DRIVES WILL BE LOST"):
		return
	if subprocess.run(cmd).returncode != 0:
		input("zpool create failed, press enter to continue")
		return
	input(f"Pool {poolname} created, press enter to continue")

def destroy_zfs_pool():
	pool = select_pool()
	if pool is None:
		return
	if input(f"Type the pool name ({pool}) to destroy it and ALL its data: ").strip() != pool:
		input("Name did not match, nothing destroyed, press enter to continue")
		return
	res = subprocess.run(["zpool", "destroy", pool])
	input(("Pool " + pool + " destroyed" if res.returncode == 0 else "zpool destroy failed") + ", press enter to continue")

def import_zfs_pool():
	pool = select_item(list_importable_pools(), "pool to import")
	if pool is None:
		return
	if confirm(f"Import {pool}?"):
		res = subprocess.run(["zpool", "import", "-f", pool])
		input(("Pool " + pool + " imported" if res.returncode == 0 else "zpool import failed") + ", press enter to continue")

def set_zfs_pool_mount():
	pool = select_pool()
	if pool is None:
		return
	mntpoint = input("Mount point (absolute path, or none/legacy): ").strip()
	if mntpoint not in ("none", "legacy"):
		mntpoint = mntpoint.rstrip("/")
		if not mntpoint.startswith("/"):
			input("Mount point must be an absolute path, press enter to continue")
			return
	res = subprocess.run(["zfs", "set", f"mountpoint={mntpoint}", pool])
	input(("Mount point set" if res.returncode == 0 else "zfs set failed") + ", press enter to continue")

def create_zfs_dataset():
	input("TODO, press enter to continue")

def check_zpool_status():
	pool = select_pool()
	if pool is None:
		return
	subprocess.run(["zpool", "status", pool])
	subprocess.run(["zfs", "get", "compression,mountpoint", pool])
	input("Press enter to continue")
