# Hardware functions
import os
import fcntl
import shlex
import time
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

#---------------
# I2C sensor test (bus 1, GPIO 2/3)
# Registers checked against Adafruit's CircuitPython drivers for each chip
#---------------
def i2c_scan(bus=1):
	"""Addresses that answer on the bus, from i2cdetect."""
	out = subprocess.run(["i2cdetect", "-y", str(bus)], capture_output=True, text=True).stdout
	found = []
	for line in out.splitlines()[1:]:
		for cell in line.split(":", 1)[-1].split():
			if cell not in ("--", "UU"):
				found.append(int(cell, 16))
	return found

def s16(lo, hi):
	"""Two register bytes to a signed 16-bit number."""
	v = lo | (hi << 8)
	return v - 65536 if v > 32767 else v

def i2c_read(addr, n, busnum=1):
	"""Read n bytes from a device in one I2C transaction (no register address), as the BH1750 needs."""
	fd = os.open(f"/dev/i2c-{busnum}", os.O_RDWR)
	try:
		fcntl.ioctl(fd, 0x0703, addr) # I2C_SLAVE
		return os.read(fd, n)
	finally:
		os.close(fd)

def read_regs(bus, addr, reg, n):
	return [bus.read_byte_data(addr, reg + i) for i in range(n)]

def test_lsm6dsox(bus, addr):
	"""Accelerometer + gyroscope. WHO_AM_I 0x0F = 0x6C."""
	if bus.read_byte_data(addr, 0x0F) != 0x6C:
		return "not an LSM6DSOX (WHO_AM_I mismatch)"
	bus.write_byte_data(addr, 0x12, 0x44) # CTRL3_C: block data update, register auto-increment
	bus.write_byte_data(addr, 0x10, 0x40) # CTRL1_XL: accelerometer 104 Hz, +-2 g
	bus.write_byte_data(addr, 0x11, 0x40) # CTRL2_G: gyroscope 104 Hz, 250 dps
	time.sleep(0.1)
	a = read_regs(bus, addr, 0x28, 6)
	g = read_regs(bus, addr, 0x22, 6)
	t = read_regs(bus, addr, 0x20, 2)
	acc = [s16(a[i], a[i + 1]) * 0.061 / 1000 for i in (0, 2, 4)] # g
	gyr = [s16(g[i], g[i + 1]) * 8.75 / 1000 for i in (0, 2, 4)] # degrees/s
	temp = s16(t[0], t[1]) / 256 + 25.0
	total = sum(x * x for x in acc) ** 0.5
	return (f"accel x {acc[0]:+.2f} y {acc[1]:+.2f} z {acc[2]:+.2f} g (total {total:.2f} g, about 1.00 at rest), "
		f"gyro x {gyr[0]:+.1f} y {gyr[1]:+.1f} z {gyr[2]:+.1f} dps, temp {temp:.1f} C")

def test_lis3mdl(bus, addr):
	"""Magnetometer. WHO_AM_I 0x0F = 0x3D."""
	if bus.read_byte_data(addr, 0x0F) != 0x3D:
		return "not an LIS3MDL (WHO_AM_I mismatch)"
	bus.write_byte_data(addr, 0x20, 0x70) # CTRL_REG1: X/Y ultra-high performance, 10 Hz
	bus.write_byte_data(addr, 0x21, 0x00) # CTRL_REG2: +-4 gauss
	bus.write_byte_data(addr, 0x23, 0x0C) # CTRL_REG4: Z ultra-high performance
	bus.write_byte_data(addr, 0x22, 0x00) # CTRL_REG3: continuous measurement
	time.sleep(0.2)
	m = read_regs(bus, addr, 0x28, 6)
	mag = [s16(m[i], m[i + 1]) / 6842 * 100 for i in (0, 2, 4)] # microtesla
	total = sum(x * x for x in mag) ** 0.5
	return (f"x {mag[0]:+.1f} y {mag[1]:+.1f} z {mag[2]:+.1f} uT "
		f"(total {total:.1f} uT; the Earth's field is about 25-65)")

def test_bh1750(bus, addr):
	"""Light sensor: power on, one high-resolution reading. lux = raw / 1.2"""
	bus.write_byte(addr, 0x01) # Power on
	bus.write_byte(addr, 0x20) # One-time high resolution measurement
	time.sleep(0.18) # Worst-case conversion time
	hi, lo = i2c_read(addr, 2) # Result is 2 bytes, high byte first, in one read
	return f"{((hi << 8) | lo) / 1.2:.1f} lux"

def test_i2c_sensors():
	"""Find and read each I2C sensor on bus 1: LSM6DSOX, LIS3MDL, 2 x BH1750, PA1010D GPS."""
	if not os.path.exists("/dev/i2c-1"):
		input("I2C is not enabled - run Hardware > I2C first, press enter to continue")
		return
	try:
		import smbus
	except ImportError:
		input("python3-smbus not installed - run Hardware > I2C first, press enter to continue")
		return
	found = i2c_scan()
	print("Devices on I2C bus 1: " + (" ".join(f"0x{a:02x}" for a in found) or "none"))
	sensors = [ # (name, possible addresses, test)
		("LSM6DSOX accel/gyro", (0x6A, 0x6B), test_lsm6dsox),
		("LIS3MDL magnetometer", (0x1C, 0x1E), test_lis3mdl),
		("BH1750 light front", (0x23,), test_bh1750), # ADDR pin low
		("BH1750 light rear", (0x5C,), test_bh1750), # ADDR pin high
	]
	bus = smbus.SMBus(1)
	known = {0x10}
	allok = True
	for name, addrs, test in sensors:
		known.update(addrs)
		addr = next((a for a in addrs if a in found), None)
		if addr is None:
			print(f"{name:22} NOT FOUND (expected at {' or '.join(f'0x{a:02x}' for a in addrs)})")
			allok = False
			continue
		try:
			print(f"{name:22} 0x{addr:02x}  {test(bus, addr)}")
		except OSError as e:
			print(f"{name:22} 0x{addr:02x}  read failed: {e}")
			allok = False
	# GPS
	if 0x10 in found:
		try:
			subprocess.run(["python3", "-c", GPS_CHECK], timeout=20)
		except subprocess.TimeoutExpired:
			print("GPS check timed out")
	else:
		print(f"{'PA1010D GPS':22} NOT FOUND (expected at 0x10) - check SDA/SCL on GPIO 2/3 and power")
		allok = False
	# Anything else on the bus
	for a in found:
		if a not in known:
			print(f"{'Other device':22} 0x{a:02x}  not identified")
	bus.close()
	input(f"I2C sensor test {'done' if allok else 'done - some sensors missing or failed'}, press enter to continue")

#---------------
# Stepper motors - 28BYJ-48 through ULN2803A (GPIO high = coil on)
#---------------
# GPIO numbers in wire order orange, yellow, pink/purple, blue
STEPPERS = {
	"Drive L": (4, 18, 17, 27),
	"Drive R": (10, 24, 22, 23),
	"Drive T": (9, 25, 11, 8), # Turret, rotates horizontally on top
}
# Half-step sequence for orange, yellow, pink, blue: one coil, then two, round the four coils
HALF_STEPS = [(1, 0, 0, 0), (1, 1, 0, 0), (0, 1, 0, 0), (0, 1, 1, 0), (0, 0, 1, 0), (0, 0, 1, 1), (0, 0, 0, 1), (1, 0, 0, 1)]
STEPS_PER_REV = 4096 # Half steps per output shaft turn (64:1 gearbox)
# Top drive direction: positive steps turn it clockwise, viewed from above.
# If clockwise turns go anticlockwise, change this to 1.
TOP_CLOCKWISE = -1

def turn_top(degrees, delay=0.002):
	"""Turn the top drive by degrees: positive = clockwise from above, negative = anticlockwise."""
	steps = round(abs(degrees) / 360 * STEPS_PER_REV)
	direction = TOP_CLOCKWISE if degrees >= 0 else -TOP_CLOCKWISE
	run_steppers({STEPPERS["Drive T"]: direction}, steps, delay)

def run_steppers(motors, steps, delay=0.002):
	"""Turn several steppers together, in lockstep, by steps half-steps.
	motors = {pins: direction}, direction 1 or -1. All coils are switched off afterwards."""
	from gpiozero import DigitalOutputDevice
	coils = {pins: [DigitalOutputDevice(p) for p in pins] for pins in motors}
	try:
		for i in range(steps):
			for pins, direction in motors.items():
				for coil, on in zip(coils[pins], HALF_STEPS[(i * direction) % 8]):
					coil.value = on
			time.sleep(delay)
	finally:
		for group in coils.values(): # Coils left on get hot and waste power
			for coil in group:
				coil.off()
				coil.close()

def run_stepper(pins, steps, delay=0.002):
	"""Turn one stepper by steps half-steps (negative = reverse)."""
	run_steppers({pins: 1 if steps >= 0 else -1}, abs(steps), delay)

def test_steppers():
	"""Turn each stepper 1/8 turn (45 degrees) forward and back so you can check direction and wiring."""
	import importlib.util
	if importlib.util.find_spec("gpiozero") is None:
		input("python3-gpiozero not installed (sudo apt install python3-gpiozero), press enter to continue")
		return
	spi_pins = {8, 9, 10, 11}
	if os.path.exists("/dev/spidev0.0") and any(spi_pins & set(p) for p in STEPPERS.values()):
		input("SPI is enabled, so GPIO 8-11 belong to SPI - turn off dtparam=spi=on in config.txt and reboot, press enter to continue")
		return
	print("Each motor turns 1/8 turn forward, pauses, then turns back.")
	steps = STEPS_PER_REV // 8
	for name, pins in STEPPERS.items():
		if not confirm(f"Test {name} (GPIO {', '.join(map(str, pins))})?"):
			continue
		try:
			if name == "Drive T":
				print(f"{name}: clockwise (from above)...")
				turn_top(45)
				time.sleep(0.5)
				print(f"{name}: back anticlockwise...")
				turn_top(-45)
				print(f"{name}: done - did it turn clockwise first, then return to where it started?")
				continue
			print(f"{name}: forward...")
			run_stepper(pins, steps)
			time.sleep(0.5)
			print(f"{name}: back...")
			run_stepper(pins, -steps)
			print(f"{name}: done - did it turn smoothly both ways and return to where it started?")
		except Exception as e:
			print(f"{name}: failed - {e}")
	input("Stepper test done, press enter to continue")

#---------------
# Drive test - both wheels together
#---------------
# Wheel direction for "forward". The motors face opposite ways, so one turns each way.
# If the robot goes backwards when told forward, flip both; if it spins, flip one.
LEFT_FORWARD = 1
RIGHT_FORWARD = -1

def test_drive():
	"""Drive forward 1 wheel turn, back 1 turn, spin left 1 turn, spin right 1 turn."""
	import importlib.util
	if importlib.util.find_spec("gpiozero") is None:
		input("python3-gpiozero not installed (sudo apt install python3-gpiozero), press enter to continue")
		return
	left, right = STEPPERS["Drive L"], STEPPERS["Drive R"]
	if os.path.exists("/dev/spidev0.0") and {8, 9, 10, 11} & set(left + right):
		input("SPI is enabled, so GPIO 8-11 belong to SPI - turn off dtparam=spi=on in config.txt and reboot, press enter to continue")
		return
	moves = [ # (name, left direction, right direction)
		("Forward", LEFT_FORWARD, RIGHT_FORWARD),
		("Reverse", -LEFT_FORWARD, -RIGHT_FORWARD),
		("Spin left", -LEFT_FORWARD, RIGHT_FORWARD),
		("Spin right", LEFT_FORWARD, -RIGHT_FORWARD),
	]
	secs = STEPS_PER_REV * 0.002
	print(f"Each move is 1 wheel turn, about {secs:.0f} seconds. The robot should end up where it started.")
	if not confirm("Robot on the floor with clear space in front, behind and around it?"):
		return
	try:
		for name, ldir, rdir in moves:
			print(f"{name}...")
			run_steppers({left: ldir, right: rdir}, STEPS_PER_REV)
			time.sleep(1)
	except KeyboardInterrupt:
		print("Stopped") # Ctrl+C stops the robot; coils are switched off by run_steppers
	except Exception as e:
		print(f"Drive failed - {e}")
	input("Drive test done - if forward went backwards, flip LEFT_FORWARD and RIGHT_FORWARD; "
		"if forward spun, flip one of them. Press enter to continue")
