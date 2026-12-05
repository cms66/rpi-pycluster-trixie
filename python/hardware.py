# Hardware functions
import os
import python.variables as pvar

BOOTCONFIG = "/boot/firmware/config.txt"

def is_pi5():
	with open("/proc/device-tree/model", "rb") as f:
		model = f.read().rstrip(b"\0").decode()
	return "Raspberry Pi 5" in model or "Compute Module 5" in model

def read_bootconfig():
	with open(BOOTCONFIG) as f:
		return f.read().splitlines()

def write_bootconfig(lines):
	with open(BOOTCONFIG, "w") as f:
		f.write("\n".join(lines) + "\n")

def setup_pcie():
	if not is_pi5():
		input("PCIe Gen 3 not available, press enter to continue")
		return
	lines = read_bootconfig()
	stripped = [l.strip() for l in lines]
	if "dtparam=pciex1_gen=3" in stripped:
		input("PCIe Gen 3 already enabled, press enter to continue")
		return
	input("PCIe Gen 3 is not officially supported and can cause errors with some drives/HATs, press enter to continue")
	if input("Enable PCIe Gen 3? (Y/N): ").strip().lower() != "y":
		return
	if "dtparam=pciex1" not in stripped:
		lines.append("dtparam=pciex1")
	lines.append("dtparam=pciex1_gen=3")
	write_bootconfig(lines)
	input("PCIe Gen 3 enabled (reboot required), press enter to continue")

def set_pcie_gen2():
	"""Return PCIe to the default Gen 2 speed. Keeps dtparam=pciex1 so the connector stays enabled."""
	if not is_pi5():
		input("PCIe speed setting is only for Pi 5 / CM5, press enter to continue")
		return
	lines = read_bootconfig()
	newlines = [l for l in lines if not l.strip().startswith("dtparam=pciex1_gen=")]
	if len(newlines) == len(lines):
		input("PCIe already at Gen 2 (default), press enter to continue")
		return
	write_bootconfig(newlines)
	input("PCIe set to Gen 2 (reboot required), press enter to continue")

def setup_cam_csi():
	input("CSI Cam = TODO - press enter to continue")
