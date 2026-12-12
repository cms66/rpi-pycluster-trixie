# SDM functions
# Imports
import os
import json
import lzma
import shutil
import subprocess
import getpass
import re
import tempfile
import time
import urllib.request
from pathlib import Path
import python.variables as pvar
from python.utils import confirm, select_item, list_disks

CATEGORIES_URL = "https://downloads.raspberrypi.org/operating-systems-categories.json"

def get_imgdir():
	"""Image directory: imgdirectory= in custom.conf, otherwise the default in variables.py."""
	return pvar.arrconf.get("imgdirectory", pvar.defimgdir)

def install_sdm_server():
	os.system("apt-get -y install rpiboot") # For Compute module eMMC drives
	os.system("curl -L https://raw.githubusercontent.com/gitbls/sdm/master/install-sdm | bash")
	imgdir = get_imgdir()
	for sub in ("archive", "current", "latest"):
		os.makedirs(f"{imgdir}/{sub}", exist_ok=True)
	input("SDM server install done, press enter to continue")
	
def install_sdm_client():
	input("install client - TODO, press enter to continue")

def update_latest_images():
	input("update latest images - TODO, press enter to continue")

def _first_release_date(node):
	"""Return the first "releaseDate" value in document order (matches grep | head -n 1)."""
	if isinstance(node, dict):
		for key, value in node.items():
			if key == "releaseDate" and isinstance(value, str):
				return value
			found = _first_release_date(value)
			if found:
				return found
	elif isinstance(node, list):
		for item in node:
			found = _first_release_date(item)
			if found:
				return found
	return None

def get_latest_version():
	with urllib.request.urlopen(CATEGORIES_URL) as resp:
		data = json.load(resp)
	version = _first_release_date(data)
	if not version:
		raise RuntimeError("Could not find releaseDate in " + CATEGORIES_URL)
	return version

def download(url, dest_dir):
	"""Download url into dest_dir (like wget -P) and return the saved path."""
	dest = dest_dir / url.rsplit("/", 1)[-1]
	print(f"Downloading {url}")
	with urllib.request.urlopen(url) as resp, open(dest, "wb") as out:
		shutil.copyfileobj(resp, out, length=1024 * 1024)
	return dest

def extract_xz(xz_path):
	"""Decompress file.img.xz to file.img and remove the .xz (like unxz)."""
	img_path = xz_path.with_suffix("")
	with lzma.open(xz_path, "rb") as src, open(img_path, "wb") as dst:
		shutil.copyfileobj(src, dst, length=1024 * 1024)
	xz_path.unlink()
	return img_path

def download_latest_os_images():
	imgdir = get_imgdir()
	latest_dir = Path(imgdir) / "latest"
	# Latest images - TODO - check releaseDate is in url
	try:
		verlatest = get_latest_version()
	except Exception as e:
		input(f"Could not get latest version ({e}), press enter to continue")
		return
	verdownload = verlatest
	url64lite = f"https://downloads.raspberrypi.org/raspios_lite_arm64/images/raspios_lite_arm64-{verlatest}/{verdownload}-raspios-trixie-arm64-lite.img.xz"
	url64desk = f"https://downloads.raspberrypi.org/raspios_arm64/images/raspios_arm64-{verlatest}/{verdownload}-raspios-trixie-arm64.img.xz"
	# Replace uncustomized latest images
	# TODO - check if new versions available
	latest_dir.mkdir(parents=True, exist_ok=True)
	for old in latest_dir.glob("*.img"):
		old.unlink()
	input(f"Dir = {latest_dir}/")
	# Download latest images and extract
	print("Downloading latest images")
	try:
		downloaded = [download(url, latest_dir) for url in (url64lite, url64desk)]
		print("Downloads done, extracting images")
		for xz in downloaded:
			img = extract_xz(xz)
			shutil.chown(img, user=pvar.usrname, group=pvar.usrname)
	except Exception as e:
		input(f"Download/extract failed ({e}), press enter to continue")
		return
	input(f"Downloads for {verlatest} to {latest_dir} complete, press enter to continue")

def select_file(dirpath, pattern="*.img"):
	"""Show numbered list of files in dirpath matching pattern, return chosen Path or None."""
	files = sorted(Path(dirpath).glob(pattern))
	if not files:
		input(f"No {pattern} files in {dirpath}, press enter to continue")
		return None
	name = select_item([f.name for f in files], "image")
	return Path(dirpath) / name if name else None

def modify_image():
	imgdir = Path(get_imgdir())
	# Select latest or current directory
	userdir = input("Use Latest or Current image? (L/C): ").lower()
	if userdir == "l":
		dirlist = "latest" # Copy to current, then customize
	elif userdir == "c":
		dirlist = "current" # Modify a current image
	else:
		input("Invalid option, press enter to continue")
		return
	imgsel = select_file(imgdir / dirlist)
	if imgsel is None:
		return
	input(f"Modify image: {imgsel.name}")

	if dirlist == "current":
		imgmod = imgsel
		input(f"Image to modify = {imgmod}")
		subprocess.run(["sdm", "--explore", str(imgmod)])
		return

	# Latest: ask everything first so an invalid answer doesn't leave a half-made copy
	imgid = input("Add identifier to image name: ").strip()
	if not imgid:
		input("No identifier entered, press enter to continue")
		return
	imgmod = imgdir / "current" / f"{imgsel.stem}-{imgid}.img"
	if imgmod.exists():
		input(f"{imgmod} already exists, press enter to continue")
		return
	input(f"New image: {imgmod.name}")
	usrcon = input("Use WiFi or Ethernet? (W/E): ").lower()
	if usrcon == "w":
		try:
			network = ("ifname=wlan0|ctype=wifi"
				f"|wifi-ssid={pvar.arrconf['wifissid']}"
				f"|wifi-password={pvar.arrconf['wifipassword']}"
				f"|wificountry={pvar.arrconf['wificountry']}|noipv6")
		except KeyError as e:
			input(f"{e} missing from custom.conf, press enter to continue")
			return
	elif usrcon == "e":
		network = "ifname=eth0|noipv6"
	else:
		input("Invalid option, press enter to continue")
		return
	usrpass = getpass.getpass(f"Password for {pvar.usrname}: ")
	if not usrpass or "|" in usrpass:
		input("Password must not be empty or contain |, press enter to continue")
		return

	# Copy to current for modification
	print(f"Copying image {imgsel.name} to {imgmod.name}")
	imgmod.parent.mkdir(parents=True, exist_ok=True)
	shutil.copyfile(imgsel, imgmod)
	shutil.chown(imgmod, user=pvar.usrname, group=pvar.usrname)
	imgmod.chmod(0o664)

	cmd = ["sdm", "--customize",
		# Delete pi first so the user gets uid 1000 - every node must use the same uid (NFS shares by number)
		"--plugin", "user:deluser=pi",
		"--plugin", f"user:adduser={pvar.usrname}|uid=1000|password={usrpass}",
		"--plugin", "L10n:host",
		"--plugin", "disables:piwiz",
		"--plugin", f"network:{network}",
		"--extend", "--expand-root", "--regen-ssh-host-keys", "--restart",
		str(imgmod)]
	result = subprocess.run(cmd)
	if result.returncode != 0:
		input(f"sdm failed (exit code {result.returncode}), {imgmod} may be incomplete, press enter to continue")
		return
	input(f"Image {imgmod} customized, press enter to continue")

def run_rpiboot(timeout=30):
	"""Run rpiboot to expose a Compute Module eMMC as a drive. Return True if it finished."""
	if shutil.which("rpiboot") is None:
		input("rpiboot not installed (run SDM - Install Server), press enter to continue")
		return False
	try:
		res = subprocess.run(["rpiboot"], capture_output=True, text=True, timeout=timeout)
	except subprocess.TimeoutExpired:
		return False
	lines = res.stdout.strip().splitlines()
	return bool(lines) and lines[-1].strip() == "Second stage boot server done"

def refresh_drives():
	subprocess.run(["udevadm", "control", "--reload-rules"])
	subprocess.run(["udevadm", "trigger"])
	subprocess.run(["udevadm", "settle"])

def wait_for_new_drive(before, timeout=60):
	"""After rpiboot, the Compute Module takes a few seconds to start and present its eMMC.
	Wait until a disk not in 'before' appears with a non-zero size. Return its name or None."""
	print("Waiting for the Compute Module drive to appear", end="", flush=True)
	for _ in range(timeout // 2):
		refresh_drives()
		free, used = list_disks()
		for dev in free:
			if dev["name"] not in before and dev.get("size") not in (None, "", "0B"):
				print(f" found {os.path.basename(dev['name'])} ({dev['size']})")
				return os.path.basename(dev["name"])
		print(".", end="", flush=True)
		time.sleep(2)
	print(" not found")
	return None

def select_drive():
	"""List whole disks that are safe to burn, return chosen device name (e.g. sda) or None.
	Disks with any mounted partition (including the system disk) are excluded."""
	drives, skipped = list_disks()
	for dev in skipped:
		print(f"Not listed (mounted): {os.path.basename(dev['name'])}")
	if not drives:
		input("No unmounted drives found, press enter to continue")
		return None
	labels = []
	for dev in drives:
		desc = " ".join(x for x in (dev.get("size"), dev.get("tran"), dev.get("model")) if x)
		labels.append(f"{os.path.basename(dev['name'])}\t{desc}".expandtabs(4))
	sel = select_item(labels, "drive")
	return os.path.basename(drives[labels.index(sel)]["name"]) if sel else None

def copy_boot_files(drv, files=("custom.conf", "hosts.txt"), srcdir="/boot/firmware"):
	"""Mount the boot partition of a freshly burned drive and copy this node's config files to it."""
	refresh_drives()
	out = subprocess.run(["lsblk", "-ln", "-o", "NAME,TYPE", f"/dev/{drv}"], capture_output=True, text=True).stdout
	parts = [line.split()[0] for line in out.splitlines() if line.split()[1:] == ["part"]]
	if not parts:
		input(f"No partitions found on {drv}, copy {', '.join(files)} manually, press enter to continue")
		return
	bootpart = f"/dev/{parts[0]}"
	mnt = tempfile.mkdtemp(prefix="sdmboot-")
	if subprocess.run(["mount", bootpart, mnt]).returncode != 0:
		os.rmdir(mnt)
		input(f"Could not mount {bootpart}, copy {', '.join(files)} manually, press enter to continue")
		return
	try:
		for name in files:
			src = Path(srcdir) / name
			if src.is_file():
				shutil.copyfile(src, Path(mnt) / name)
				print(f"Copied {src} to {bootpart}")
			else:
				print(f"{src} not found, not copied")
	finally:
		subprocess.run(["sync"])
		if subprocess.run(["umount", mnt]).returncode == 0:
			os.rmdir(mnt)
		else:
			print(f"Could not unmount {mnt}, run: sudo umount {mnt}")

def burn_image():
	imgdir = Path(get_imgdir())
	# Select image from current
	imgburn = select_file(imgdir / "current")
	if imgburn is None or not confirm(f"{imgburn.name} selected - Continue?"):
		return
	# Check if rpiboot needed (for Compute Module eMMC drive)
	if confirm("Run rpiboot for Compute Module?"):
		before = {d["name"] for d in sum(list_disks(), [])} # Drives already present
		print("Running rpiboot (up to 30 seconds)...")
		if not run_rpiboot():
			input("Outcome: rpiboot did not finish - check the J2 jumper and USB cable, press enter to continue")
			return
		drv = wait_for_new_drive(before)
		bootres = f"Drive available ({drv})" if drv else "rpiboot finished but no new drive appeared"
		input(f"Outcome: {bootres}, press enter to continue")
	refresh_drives()
	# Select drive
	drvsel = select_drive()
	if drvsel is None or not confirm(f"{drvsel} selected - Continue?"):
		return
	inphost = input("Hostname: ").strip()
	if not re.fullmatch(r"[A-Za-z0-9]([A-Za-z0-9-]{0,61}[A-Za-z0-9])?", inphost):
		input("Invalid hostname (letters, digits and -, max 63), press enter to continue")
		return
	if not confirm(f"Burn {imgburn} to /dev/{drvsel} with hostname {inphost}? ALL DATA ON {drvsel} WILL BE LOST"):
		return
	result = subprocess.run(["sdm", "--burn", f"/dev/{drvsel}", "--hostname", inphost, "--expand-root", str(imgburn)])
	if result.returncode != 0:
		input(f"sdm burn failed (exit code {result.returncode}), press enter to continue")
		return
	copy_boot_files(drvsel)
	input(f"Burn {imgburn} to {drvsel} with hostname {inphost} complete - press enter to continue")
