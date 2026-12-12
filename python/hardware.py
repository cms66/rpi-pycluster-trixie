# Hardware functions
import os
import shlex
import subprocess
import python.variables as pvar
from python.utils import confirm, select_item, pip_to_shared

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

#---------------
# CSI cameras
#---------------
CAM_BLOCK = "# Compute Module cameras - set by setup menu"

def pi_model():
	with open("/proc/device-tree/model", "rb") as f:
		return f.read().rstrip(b"\0").decode()

def camera_list():
	"""The cameras you have, from custom.conf, e.g. cams=("imx708" "imx219" "ov5647")."""
	return shlex.split(pvar.arrconf.get("cams", "").strip().strip("()"))

def setup_cam_csi():
	# python3-picamera2
	res = subprocess.run(["dpkg-query", "--show", "--showformat=${Status}", "python3-picamera2"],
		capture_output=True, text=True)
	if res.stdout.strip() == "install ok installed":
		print("python3-picamera2 already installed")
	elif subprocess.run(["apt-get", "-y", "install", "--no-install-recommends", "python3-picamera2"]).returncode == 0:
		print("python3-picamera2 installed")
	else:
		print("python3-picamera2 install failed")
	# Cameras detected now
	print("Cameras detected:")
	subprocess.run(["rpicam-hello", "--list-cameras"])
	# Compute Modules need cameras set manually in config.txt
	model = pi_model()
	print(f"Model = {model}")
	if "Compute Module" in model:
		show_cam_config()
		if confirm("Change camera configuration?"):
			update_cam_config(model)
	input("CSI camera setup done, press enter to continue")

def show_cam_config():
	lines = read_bootconfig()
	cam_lines = [l for l in lines if l.strip().startswith(("camera_auto_detect", "dtoverlay="))
		and (l.strip().startswith("camera_auto_detect") or l.split("=", 1)[1].split(",")[0].strip() in camera_list())]
	print("Current camera settings in config.txt:")
	print("\n".join("  " + l for l in cam_lines) if cam_lines else "  none (camera auto detect)")

def update_cam_config(model):
	"""Choose a camera for each connector and write it to config.txt (reboot required).
	Manual camera overlays only work with camera_auto_detect=0; CAM1 is the default port, ,cam0 selects CAM0."""
	cams = camera_list()
	choice = {}
	for port in ("1", "0"):
		print(f"Camera on CAM/DISP{port}:")
		options = cams + ["none"]
		sel = select_item(options, f"camera for CAM/DISP{port}")
		if sel is None:
			return
		choice[port] = None if sel == "none" else sel
	if choice["0"] == "imx500":
		input("imx500 (AI Camera) is only supported on CAM/DISP1, press enter to continue")
		return
	lines = read_bootconfig()
	# Remove the previous block written by this menu
	if CAM_BLOCK in lines:
		start = lines.index(CAM_BLOCK)
		end = start + 1
		while end < len(lines) and (lines[end].startswith("camera_auto_detect=0") or lines[end].startswith("dtoverlay=")):
			end += 1
		del lines[start:end]
	# camera_auto_detect=1 elsewhere would stop manual overlays working
	lines = [("#" + l + " # disabled by setup menu" if l.strip() == "camera_auto_detect=1" else l) for l in lines]
	if choice["1"] or choice["0"]:
		block = [CAM_BLOCK, "camera_auto_detect=0"]
		if choice["1"]:
			block.append(f"dtoverlay={choice['1']}")
		if choice["0"]:
			block.append(f"dtoverlay={choice['0']},cam0")
		lines += block
	else: # No cameras chosen - go back to auto detect
		lines = [(l.split(" # disabled by setup menu")[0].lstrip("#") if l.endswith("# disabled by setup menu") else l) for l in lines]
	write_bootconfig(lines)
	print(f"CAM/DISP1: {choice['1'] or 'none'}, CAM/DISP0: {choice['0'] or 'none'}")
	if choice["1"] and "Compute Module 5" in model:
		print("CAM/DISP1 on the CM5 IO Board needs both J6 jumpers fitted")
	input("Camera config updated (reboot required), press enter to continue")

#---------------
# I2C
#---------------
def setup_i2c():
	"""Install I2C tools and enable the ARM I2C bus (GPIO 2/3) using raspi-config, which sets
	dtparam=i2c_arm=on in config.txt, adds i2c-dev to /etc/modules once, and enables both now."""
	ok = subprocess.run(["apt-get", "-y", "install", "i2c-tools", "python3-smbus", "gpiod"]).returncode == 0
	if not ok:
		print("Package install failed")
	if subprocess.run(["raspi-config", "nonint", "do_i2c", "0"]).returncode != 0:
		input("raspi-config could not enable I2C, press enter to continue")
		return
	if os.path.exists("/dev/i2c-1"):
		print("I2C bus 1 enabled - devices found (addresses shown, -- = none):")
		subprocess.run(["i2cdetect", "-y", "1"])
	else:
		print("I2C enabled in config.txt - /dev/i2c-1 will appear after a reboot")
	input(f"I2C setup {'done' if ok else 'done, but packages failed'}, press enter to continue")

#---------------
# GPS - Pimoroni PA1010D (I2C address 0x10)
#---------------
GPS_CHECK = """
import time
from pa1010d import PA1010D
gps = PA1010D()
end = time.time() + 10
try:
	while time.time() < end:
		if gps.update():
			d = gps.data
			print(f"GPS responding - fix quality {d.get('gps_qual')}, satellites {d.get('num_sats')}, "
				f"lat {d.get('latitude')}, lon {d.get('longitude')}")
			break
		time.sleep(0.5)
	else:
		print("GPS: no data in 10 seconds")
except OSError:
	print("GPS not answering at I2C address 0x10 - check wiring and power (i2cdetect -y -r 1)")
"""

def setup_gps_pa1010d():
	"""Install Pimoroni's pa1010d library (and pynmea2) for every node, then check the GPS answers.
	It also needs python3-smbus, which the I2C option installs."""
	subprocess.run(["apt-get", "-y", "install", "python3-smbus"])
	ok, msg = pip_to_shared(["pa1010d"], ["pa1010d", "pynmea2"])
	print(f"pa1010d install {'done' if ok else 'FAILED'} ({msg})")
	if ok:
		if not os.path.exists("/dev/i2c-1"):
			print("I2C is not enabled - run Hardware > I2C first")
		else:
			try:
				subprocess.run(["python3", "-c", GPS_CHECK], timeout=20)
			except subprocess.TimeoutExpired:
				print("GPS check timed out")
			print("(No fix indoors is normal - the GPS needs a view of the sky)")
	input("GPS setup done, press enter to continue")

#---------------
# Python - USB (pyusb)
#---------------
def setup_python_usb():
	"""Install pyusb (imported as usb) for every node. It needs the libusb-1.0 library on each node."""
	subprocess.run(["apt-get", "-y", "install", "libusb-1.0-0"])
	ok, msg = pip_to_shared(["pyusb"], ["usb"])
	if ok: # Check system python3 can import it from the shared folder
		res = subprocess.run(["python3", "-c", "import usb; print(usb.__version__)"], capture_output=True, text=True)
		ok = res.returncode == 0
		msg = f"pyusb {res.stdout.strip()} {msg}" if ok else "installed, but python3 cannot import usb"
	input(f"Python - USB setup {'done' if ok else 'FAILED'} ({msg}), press enter to continue")
