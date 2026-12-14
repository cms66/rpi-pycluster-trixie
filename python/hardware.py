# Hardware functions
import os
import io
import sys
import fcntl
import shlex
import time
import subprocess
import contextlib
from datetime import datetime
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
# Hailo-8 / Hailo-8L AI accelerator (M.2 module on PCIe, Pi 5 / CM5 only)
#---------------
HAILO_VENDOR = "0x1e60" # Hailo Technologies PCI vendor ID

def hailo_pci_devices():
	"""Return sysfs paths of Hailo devices on the PCIe bus."""
	base = "/sys/bus/pci/devices"
	found = []
	for dev in sorted(os.listdir(base)) if os.path.isdir(base) else []:
		try:
			with open(os.path.join(base, dev, "vendor")) as f:
				if f.read().strip() == HAILO_VENDOR:
					found.append(os.path.join(base, dev))
		except OSError:
			pass
	return found

def read_sys(path):
	try:
		with open(path) as f:
			return f.read().strip()
	except OSError:
		return "?"

def pkg_version(pkg):
	r = subprocess.run(["dpkg-query", "-W", "-f", "${Version}", pkg], capture_output=True, text=True)
	return r.stdout.strip() if r.returncode == 0 else None

def setup_hailo():
	"""Install the Hailo-8/8L driver, firmware and runtime (hailo-all) on Trixie."""
	if not is_pi5():
		input("Hailo AI accelerators need a Pi 5 / CM5, press enter to continue")
		return
	if pkg_version("hailo-h10-all"):
		input("hailo-h10-all (Hailo-10H) is installed and can't coexist with hailo-all - remove it first, press enter to continue")
		return
	if not hailo_pci_devices():
		print("No Hailo device found on PCIe - check the module is seated, the ribbon/FPC cable and that PCIe is enabled.")
		if not confirm("Install the Hailo software anyway?"):
			return
	if "dtparam=pciex1_gen=3" not in [l.strip() for l in read_bootconfig()] and \
		confirm("PCIe is at Gen 2 - Raspberry Pi recommends Gen 3 for the Hailo module. Enable Gen 3?"):
		lines = read_bootconfig()
		if "dtparam=pciex1" not in [l.strip() for l in lines]:
			lines.append("dtparam=pciex1")
		lines.append("dtparam=pciex1_gen=3")
		write_bootconfig(lines)
		print("PCIe Gen 3 enabled")
	# DKMS builds the driver for the running kernel, so it needs that kernel's headers
	kernel = os.uname().release
	subprocess.run(["apt-get", "update"])
	ok = subprocess.run(["apt-get", "-y", "install", "dkms"]).returncode == 0
	ok = ok and subprocess.run(["apt-get", "-y", "install", "hailo-all"]).returncode == 0
	if not ok:
		input("Hailo install failed - see the errors above, press enter to continue")
		return
	if not os.path.exists(f"/lib/modules/{kernel}/build"):
		input(f"Kernel headers for the running kernel ({kernel}) are missing, so the Hailo driver could not be built. "
			"Run apt full-upgrade, reboot, then run this again. Press enter to continue")
		return
	input("Hailo-8 software installed - reboot, then run Hailo-8 - Test. Press enter to continue")

def run_hailo_test():
	"""Check the Hailo module is seen on PCIe, the driver and firmware loaded, and versions match."""
	devs = hailo_pci_devices()
	if not devs:
		print("PCIe: no Hailo device found - check the module is seated, the cable, and dtparam=pciex1 in config.txt")
	for d in devs:
		dev = os.path.basename(d)
		speed = read_sys(f"{d}/current_link_speed")
		gen = {"2.5": "Gen 1", "5.0": "Gen 2", "8.0": "Gen 3"}.get(speed.split()[0], "")
		print(f"PCIe: Hailo at {dev}, device {read_sys(f'{d}/device')}, link {speed} ({gen}) x{read_sys(f'{d}/current_link_width')}")
	# Driver and versions
	drv = read_sys("/sys/module/hailo_pci/version") if os.path.isdir("/sys/module/hailo_pci") else None
	lib = pkg_version("hailort")
	print(f"Driver: hailo_pci {'loaded, version ' + drv if drv else 'NOT loaded'}")
	print(f"Library: hailort {lib or 'NOT installed'}")
	print(f"Device node: {'/dev/hailo0 present' if os.path.exists('/dev/hailo0') else '/dev/hailo0 missing'}")
	if drv and lib and drv != "?" and not lib.startswith(drv):
		print("Driver and library versions differ - an old driver may be loading; run apt full-upgrade and reboot")
	# Kernel log
	r = subprocess.run(["dmesg"], capture_output=True, text=True)
	lines = [l for l in r.stdout.splitlines() if "hailo" in l.lower()]
	print("Kernel log (last Hailo lines):")
	for l in lines[-8:] or ["  none"]:
		print("  " + l)
	# Firmware identify
	ok = False
	if subprocess.run(["which", "hailortcli"], capture_output=True).returncode != 0:
		print("hailortcli not found - run Hailo-8 - Install first")
	else:
		try:
			r = subprocess.run(["hailortcli", "fw-control", "identify"], capture_output=True, text=True, timeout=30)
			print("hailortcli fw-control identify:")
			print((r.stdout + r.stderr).rstrip())
			ok = r.returncode == 0
		except subprocess.TimeoutExpired:
			print("hailortcli timed out")
	return "Hailo test done" if ok else "Hailo test done - device not responding, see above"

def test_hailo():
	run_and_save(run_hailo_test, "hailo")

#---------------
# Hailo-8 camera demo - live object detection etc. on a CSI camera
#---------------
HAILO_ASSETS = "/usr/share/rpi-camera-assets" # Post-processing JSON files from rpicam-apps/hailo-all
DT_SYMBOLS = "/proc/device-tree/__symbols__"
STREAM_PORT = 8000
CAM_PORTS = {"Front (CAM/DISP0)": "0", "Rear (CAM/DISP1)": "1"}
# Image rotation per connector (0 or 180) - both cameras are mounted upside down
CAM_ROTATION = {"0": 180, "1": 180}

def list_rpicams():
	"""Cameras libcamera can see, as (index, sensor, device tree path)."""
	import re
	out = subprocess.run(["rpicam-hello", "--list-cameras"], capture_output=True, text=True).stdout
	return [(int(m[1]), m[2], m[3]) for m in re.finditer(r"^\s*(\d+)\s*:\s*(\S+).*?\((/\S+)\)", out, re.M)]

def camera_on_port(port, cams):
	"""Find the camera on CAM/DISP<port> by matching its I2C bus in the device tree."""
	try:
		with open(f"{DT_SYMBOLS}/i2c_csi_dsi{port}") as f:
			node = f.read().strip("\0\n ").rsplit("/", 1)[-1] # e.g. i2c@88000
	except OSError:
		return None
	return next(((i, sensor) for i, sensor, path in cams if f"/{node}/" in path), None)

def hailo_cameras():
	"""Detected cameras as dicts: id, label, index, sensor, rotation. Front/rear are found by connector."""
	cams = list_rpicams()
	out, used = [], set()
	for label, port in CAM_PORTS.items():
		found = camera_on_port(port, cams)
		if found:
			out.append({"id": label.split()[0].lower(), "label": label, "index": found[0], "sensor": found[1],
				"rotation": CAM_ROTATION.get(port, 0)})
			used.add(found[0])
	for i, sensor, path in cams: # Anything not matched to a connector (e.g. USB camera)
		if i not in used:
			out.append({"id": f"cam{i}", "label": f"Camera {i}", "index": i, "sensor": sensor, "rotation": 0})
	return out

def hailo_camera_demo():
	"""Run a Hailo post-processing demo: one camera as text, or every camera as a web page of tiles."""
	if not os.path.exists("/dev/hailo0"):
		input("Hailo device not found (/dev/hailo0) - run Hailo-8 - Install / Test first, press enter to continue")
		return
	models = sorted(f for f in os.listdir(HAILO_ASSETS) if f.startswith("hailo_") and f.endswith(".json")) \
		if os.path.isdir(HAILO_ASSETS) else []
	if not models:
		input(f"No Hailo demo files in {HAILO_ASSETS} - install hailo-all and rpicam-apps, press enter to continue")
		return
	cams = hailo_cameras()
	if not cams:
		input("No cameras detected - check Hardware > Camera - CSI, press enter to continue")
		return
	names = [m[len("hailo_"):-len(".json")] for m in models]
	default = "yolov8_inference" if "yolov8_inference" in names else names[0]
	print(f"Demos (yolov8_inference = object detection, pose = body points, segmentation = outlines). Usual: {default}")
	name = select_item(names, "demo")
	if name is None:
		return
	ppfile = os.path.join(HAILO_ASSETS, f"hailo_{name}.json")
	modes = ["Text only - one camera, detections printed here",
		f"Web stream - all cameras, each in its own panel (port {STREAM_PORT})"]
	mode = select_item(modes, "output")
	if mode is None:
		return
	if mode == modes[1]:
		camera_web_stream(cams, ppfile, name)
		return
	sel = select_item([f"{c['label']} - {c['sensor']}" for c in cams], "camera")
	if sel is None:
		return
	cam = next(c for c in cams if sel.startswith(c["label"] + " - "))
	cmd = ["rpicam-hello", "-t", "0", "-n", "-v", "2", "--camera", str(cam["index"]),
		"--rotation", str(cam["rotation"]), "--post-process-file", ppfile]
	if "segmentation" in name:
		cmd += ["--framerate", "20"]
	print(f"Camera {cam['index']} ({cam['sensor']}) on {cam['label']}, demo {name}. Ctrl+C stops")
	try:
		subprocess.run(cmd)
	except KeyboardInterrupt:
		pass
	input("Hailo camera demo stopped, press enter to continue")

class CameraStream:
	"""One camera running rpicam-vid as MJPEG, with the newest frame kept for any number of viewers."""
	def __init__(self, cam):
		import threading
		self.cam = cam
		self.cond = threading.Condition()
		self.frame, self.n = None, 0
		self.proc, self.log = None, None
		self.status = "starting"
		self.logpath = f"/tmp/camera_{cam['id']}.log"
		open(self.logpath, "w").close()

	def start(self, ppfile=None):
		import threading
		cam = self.cam
		cmd = ["rpicam-vid", "-t", "0", "-n", "--camera", str(cam["index"]), "--rotation", str(cam["rotation"]),
			"--codec", "mjpeg", "-q", "80", "--width", "1280", "--height", "720", "--framerate", "15", "-o", "-"]
		if ppfile:
			cmd += ["--post-process-file", ppfile]
		if self.log:
			self.log.close()
		self.log = open(self.logpath, "ab") # Kept after the stream stops, for checking errors
		self.log.write(f"\n=== {datetime.now():%H:%M:%S} {' '.join(cmd)}\n".encode())
		self.log.flush()
		self.proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=self.log)
		threading.Thread(target=self._read, args=(self.proc,), daemon=True).start()

	def _read(self, proc):
		"""rpicam-vid --codec mjpeg writes JPEGs back to back; split them and keep the newest."""
		buf = b""
		while True:
			chunk = proc.stdout.read1(65536)
			if not chunk:
				break
			buf += chunk
			while True:
				start = buf.find(b"\xff\xd8")
				end = buf.find(b"\xff\xd9", start + 2) if start >= 0 else -1
				if end < 0:
					buf = buf[start:] if start > 0 else buf
					break
				with self.cond:
					self.frame, self.n = buf[start:end + 2], self.n + 1
					self.cond.notify_all()
				buf = buf[end + 2:]

	def running(self):
		return self.proc is not None and self.proc.poll() is None

	def log_lines(self):
		"""Lines rpicam-vid wrote since the last start."""
		with open(self.logpath, errors="replace") as f:
			text = f.read()
		return [l for l in text.rsplit("\n=== ", 1)[-1].splitlines()[1:] if l.strip()]

	def last_error(self):
		lines = self.log_lines()
		return next((l for l in reversed(lines) if "ERROR" in l.upper()), lines[-1] if lines else "no output")

	def stop(self):
		if self.running():
			self.proc.terminate()
			try:
				self.proc.wait(timeout=5)
			except subprocess.TimeoutExpired:
				self.proc.kill()
		if self.log:
			self.log.close()

# Other nodes' camera pages to show as extra panels, from custom.conf, e.g. camhosts=("pinode-2:8000" "pinode-7:8000")
def camera_hosts():
	return shlex.split(pvar.arrconf.get("camhosts", "").strip().strip("()"))

CAMERA_PAGE = """<!DOCTYPE html>
<html><head><meta charset="utf-8"><title>Cameras - %(host)s</title>
<style>
body{margin:0;background:#111;color:#ccc;font-family:sans-serif}
header{padding:6px 10px;font-size:14px}
#grid{display:grid;grid-template-columns:repeat(auto-fit,minmax(420px,1fr));gap:6px;padding:6px}
.tile{background:#000;border:1px solid #333;cursor:zoom-in}
.tile p{margin:0;padding:4px 8px;font-size:13px;background:#222}
.tile img{width:100%%;display:block;aspect-ratio:16/9;object-fit:contain}
.tile .err{padding:20px;color:#e88;font-size:13px}
#full{display:none;position:fixed;inset:0;background:#000;flex-direction:column;z-index:10}
#full.on{display:flex}
#full .bar{display:flex;align-items:center;gap:10px;padding:6px 10px;background:#222;font-size:14px}
#full .bar span{flex:1}
#full button{font-size:14px;padding:6px 14px;cursor:pointer}
#full img{flex:1;min-height:0;width:100%%;object-fit:contain;cursor:zoom-out}
</style></head><body>
<header>Cameras - click a panel to view it full window</header>
<div id="grid"></div>
<div id="full"><div class="bar"><span id="fulltitle"></span><button id="back">Back to tiles (Esc)</button></div><img id="fullimg" alt=""></div>
<script>
const hosts = [""].concat(%(hosts)s); // "" = this node
const grid = document.getElementById("grid");
const full = document.getElementById("full"), fullimg = document.getElementById("fullimg");
function openFull(src, title) {
	document.getElementById("fulltitle").textContent = title;
	fullimg.src = src;
	full.classList.add("on");
}
function closeFull() {
	full.classList.remove("on");
	fullimg.removeAttribute("src"); // Drop the extra stream connection
}
document.getElementById("back").onclick = closeFull;
fullimg.onclick = closeFull;
document.addEventListener("keydown", e => { if (e.key === "Escape") closeFull(); });
function addTile(base, host, c) {
	const d = document.createElement("div");
	const title = host + " - " + c.label + " (" + c.sensor + ") - " + c.mode;
	d.className = "tile";
	d.innerHTML = "<p></p>";
	d.querySelector("p").textContent = title;
	if (c.ok) {
		const img = document.createElement("img");
		img.src = base + "/cam/" + c.id + ".mjpg";
		d.appendChild(img);
		d.onclick = () => openFull(img.src, title);
	} else {
		const e = document.createElement("div");
		e.className = "err";
		e.textContent = c.mode;
		d.appendChild(e);
	}
	grid.appendChild(d);
}
hosts.forEach(h => {
	const base = h ? "http://" + h : "";
	fetch(base + "/cameras.json").then(r => r.json())
		.then(j => j.cameras.forEach(c => addTile(base, j.host, c)))
		.catch(() => addTile("", h, {label: "no answer", sensor: "-", mode: "Camera page not running on " + h, ok: false}));
});
</script></body></html>"""

def camera_web_stream(cams, ppfile, demo):
	"""Stream every camera (Hailo demo where possible) to one web page, one panel per camera, until Ctrl+C."""
	import json
	import threading
	from http.server import ThreadingHTTPServer, BaseHTTPRequestHandler
	streams = {c["id"]: CameraStream(c) for c in cams}
	# The Hailo-8 normally serves one process, so the first camera gets the demo; if a later camera
	# can't open the Hailo it is restarted without the demo and its panel says so.
	for s in streams.values():
		label = s.cam["label"]
		print(f"Starting {label} ({s.cam['sensor']}) with {demo}...")
		s.start(ppfile)
		for _ in range(16): # Give it 4 s to start, or fail
			if not s.running() or s.n:
				break
			time.sleep(0.25)
		if s.n:
			s.status = demo
		else:
			err = s.last_error() if not s.running() else "no frames"
			s.stop()
			print(f"{label}: {demo} did not start ({err}) - running without it")
			s.start()
			time.sleep(2)
			s.status = "no detection - Hailo in use by another camera" if s.running() else f"failed: {s.last_error()}"
	page = (CAMERA_PAGE % {"host": pvar.hstname, "hosts": json.dumps(camera_hosts())}).encode()

	class Handler(BaseHTTPRequestHandler):
		def log_message(self, *args): # Keep the menu screen quiet
			pass
		def send_body(self, ctype, body):
			self.send_response(200)
			self.send_header("Content-Type", ctype)
			self.send_header("Content-Length", str(len(body)))
			self.send_header("Access-Control-Allow-Origin", "*") # Lets another node's page list these cameras
			self.end_headers()
			self.wfile.write(body)
		def do_GET(self):
			if self.path == "/":
				self.send_body("text/html", page)
			elif self.path == "/cameras.json":
				info = {"host": pvar.hstname, "cameras": [{"id": i, "label": s.cam["label"], "sensor": s.cam["sensor"],
					"mode": s.status if s.running() or s.status.startswith(("stopped", "failed")) else "stopped",
					"ok": s.running()} for i, s in streams.items()]}
				self.send_body("application/json", json.dumps(info).encode())
			elif self.path.startswith("/cam/") and self.path.endswith(".mjpg") and self.path[5:-5] in streams:
				s = streams[self.path[5:-5]]
				self.send_response(200)
				self.send_header("Cache-Control", "no-cache")
				self.send_header("Content-Type", "multipart/x-mixed-replace; boundary=frame")
				self.end_headers()
				seen = 0
				try:
					while s.running():
						with s.cond:
							s.cond.wait_for(lambda: s.n != seen, timeout=5)
							frame, seen = s.frame, s.n
						if frame is None:
							continue
						self.wfile.write(b"--frame\r\nContent-Type: image/jpeg\r\nContent-Length: "
							+ str(len(frame)).encode() + b"\r\n\r\n" + frame + b"\r\n")
				except (BrokenPipeError, ConnectionResetError):
					pass # Browser closed
			else:
				self.send_error(404)

	# Open the port in the firewall for the local subnet while streaming (only if ufw is active)
	added_rule = None
	subnet = pvar.arrconf.get("subnet", "")
	ufw = subprocess.run(["ufw", "status"], capture_output=True, text=True) if os.path.exists("/usr/sbin/ufw") else None
	if ufw and "Status: active" in ufw.stdout and subnet:
		rule = ["from", subnet, "to", "any", "port", str(STREAM_PORT), "proto", "tcp"]
		r = subprocess.run(["ufw", "allow"] + rule, capture_output=True, text=True)
		if "Rule added" in r.stdout:
			added_rule = rule
	server = None
	try:
		server = ThreadingHTTPServer(("", STREAM_PORT), Handler)
		server.daemon_threads = True
		threading.Thread(target=server.serve_forever, daemon=True).start()
		for s in streams.values():
			print(f"  {s.cam['label']}: {s.status if s.running() else 'not running'}")
		ips = subprocess.run(["hostname", "-I"], capture_output=True, text=True).stdout.split()
		ip = next((a for a in ips if "." in a), pvar.hstname)
		print(f"Streaming - open http://{ip}:{STREAM_PORT}/  (or http://{pvar.hstname}.local:{STREAM_PORT}/)")
		print("Ctrl+C stops")
		reported = set()
		while any(s.running() for s in streams.values()):
			for i, s in streams.items():
				if not s.running() and i not in reported:
					reported.add(i)
					s.status = f"stopped: {s.last_error()}"
					print(f"{s.cam['label']} stopped (exit code {s.proc.returncode}) at {datetime.now():%H:%M:%S}, last output:")
					print("\n".join("  " + l for l in s.log_lines()[-15:]))
					print(f"  Full log: {s.logpath}")
			time.sleep(0.5)
		print("All cameras stopped")
	except KeyboardInterrupt:
		print("Stopped")
	except OSError as e:
		print(f"Could not start web server on port {STREAM_PORT} - {e}")
	finally:
		if server:
			server.shutdown()
			server.server_close()
		for s in streams.values():
			s.stop()
		if added_rule:
			subprocess.run(["ufw", "delete", "allow"] + added_rule, capture_output=True)
	input("Camera web stream stopped, press enter to continue")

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
# Saving test results
#---------------
RESULTS_DIR = "/data/current"

class Tee(io.TextIOBase):
	"""Write to several streams at once, so output shows on screen and is kept."""
	def __init__(self, *streams):
		self.streams = streams
	def write(self, s):
		for st in self.streams:
			st.write(s)
		return len(s)
	def flush(self):
		for st in self.streams:
			st.flush()

def run_and_save(run, test_type):
	"""Run a test that prints its results and returns a final message (None if it stopped early),
	then offer to save what it printed to RESULTS_DIR/<test_type>_<timestamp>.txt."""
	started = datetime.now()
	buf = io.StringIO()
	with contextlib.redirect_stdout(Tee(sys.stdout, buf)):
		msg = run()
	if msg is None:
		return
	print(msg)
	path = os.path.join(RESULTS_DIR, f"{test_type}_{started:%Y%m%d_%H%M%S}.txt")
	if confirm(f"Save results to {path}?"):
		try:
			with open(path, "w") as f:
				f.write(f"Test: {test_type}\nHost: {pvar.hstname}\nStarted: {started:%Y-%m-%d %H:%M:%S}\n\n")
				f.write(buf.getvalue())
				f.write(msg + "\n")
			if os.geteuid() == 0:
				os.chown(path, pvar.usrid, pvar.usrid)
			print(f"Saved {path}")
		except OSError as e:
			print(f"Could not save {path} - {e}")
	input("Press enter to continue")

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

def run_i2c_sensors():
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
			r = subprocess.run(["python3", "-c", GPS_CHECK], timeout=20, capture_output=True, text=True)
			print((r.stdout + r.stderr).rstrip()) # Printed here so saved results include it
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
	return f"I2C sensor test {'done' if allok else 'done - some sensors missing or failed'}"

def test_i2c_sensors():
	run_and_save(run_i2c_sensors, "i2c")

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

#---------------
# Ultrasonic - 4x HC-SR04, one shared trigger, echoes through BSS138 level shifter (5V -> 3.3V)
#---------------
US_TRIGGER = 21
US_ECHOES = {"0 Front": 6, "1 Right": 12, "2 Back": 19, "3 Left": 20}
US_CM_PER_NS = 0.0000343 # Speed of sound, 343 m/s at about 20 C
US_MAX_CM = 400 # HC-SR04 range; longer echoes mean nothing in range

def open_gpiochip(lgpio):
	"""Open the GPIO header chip (pinctrl-rp1 on Pi 5/CM5, pinctrl-bcm... on older Pis)."""
	for n in range(16):
		if not os.path.exists(f"/dev/gpiochip{n}"):
			continue
		h = lgpio.gpiochip_open(n)
		if lgpio.gpio_get_chip_info(h)[3].startswith("pinctrl-"):
			return h
		lgpio.gpiochip_close(h)
	raise RuntimeError("GPIO header chip (pinctrl-*) not found")

class Ultrasonic:
	"""All HC-SR04s fire together from the shared trigger; each echo pulse is timed by kernel edge timestamps."""
	def __init__(self):
		import lgpio
		self.lg = lgpio
		self.h = open_gpiochip(lgpio)
		self.edges = {}
		self.cbs = []
		try:
			lgpio.gpio_claim_output(self.h, US_TRIGGER, 0)
			for pin in US_ECHOES.values():
				lgpio.gpio_claim_alert(self.h, pin, lgpio.BOTH_EDGES)
				self.cbs.append(lgpio.callback(self.h, pin, lgpio.BOTH_EDGES, self._edge))
		except Exception:
			self.close()
			raise

	def _edge(self, chip, gpio, level, tick):
		self.edges.setdefault(gpio, []).append((level, tick))

	def ping(self):
		"""One trigger pulse. Returns {name: cm}, with None for no echo/out of range or 'stuck' if the echo was already high."""
		lg, h = self.lg, self.h
		stuck = {name for name, pin in US_ECHOES.items() if lg.gpio_read(h, pin)}
		self.edges.clear()
		lg.gpio_write(h, US_TRIGGER, 1)
		time.sleep(0.00001) # 10 us trigger pulse (any longer is fine)
		lg.gpio_write(h, US_TRIGGER, 0)
		time.sleep(0.06) # Longest echo is about 38 ms
		result = {}
		for name, pin in US_ECHOES.items():
			if name in stuck:
				result[name] = "stuck"
				continue
			ev = self.edges.get(pin, [])
			rise = next((t for lv, t in ev if lv == 1), None)
			fall = next((t for lv, t in ev if lv == 0 and rise is not None and t > rise), None)
			cm = (fall - rise) * US_CM_PER_NS / 2 if rise is not None and fall is not None else None
			result[name] = cm if cm is not None and cm <= US_MAX_CM else None
		return result

	def close(self):
		for cb in self.cbs:
			cb.cancel()
		for pin in [US_TRIGGER] + list(US_ECHOES.values()):
			try:
				self.lg.gpio_free(self.h, pin)
			except Exception:
				pass
		self.lg.gpiochip_close(self.h)

def run_ultrasonic(rounds=10):
	"""Ping all four HC-SR04s together several times and show each distance, then a summary."""
	import importlib.util
	import statistics
	if importlib.util.find_spec("lgpio") is None:
		input("python3-lgpio not installed (sudo apt install python3-lgpio), press enter to continue")
		return
	names = list(US_ECHOES)
	print(f"Trigger GPIO {US_TRIGGER}; echoes " + ", ".join(f"{n} GPIO {p}" for n, p in US_ECHOES.items()))
	print("Put something 20-100 cm in front of each sensor to check it. Ctrl+C stops.")
	try:
		us = Ultrasonic()
	except Exception as e:
		input(f"Could not claim the GPIOs - {e} (in use by another program or overlay?), press enter to continue")
		return
	readings = {n: [] for n in names}
	stuck = set()
	try:
		print("     " + "".join(f"{n:>12}" for n in names))
		for i in range(rounds):
			r = us.ping()
			row = []
			for n in names:
				v = r[n]
				if v == "stuck":
					stuck.add(n)
					row.append("stuck")
				elif v is None:
					row.append("--")
				else:
					readings[n].append(v)
					row.append(f"{v:.1f} cm")
			print(f"{i + 1:>4} " + "".join(f"{s:>12}" for s in row))
			time.sleep(0.1)
	except KeyboardInterrupt:
		print("Stopped")
	finally:
		us.close()
	print()
	for n in names:
		vals = readings[n]
		if vals:
			print(f"{n:10} median {statistics.median(vals):6.1f} cm  ({len(vals)} of {rounds} readings)")
		elif n in stuck:
			print(f"{n:10} echo stuck high - check echo wire GPIO {US_ECHOES[n]} and level shifter")
		else:
			print(f"{n:10} no echo - nothing in range, or check 5V/GND and echo wire GPIO {US_ECHOES[n]}")
	if not any(readings.values()):
		print(f"No sensor answered - check trigger wire GPIO {US_TRIGGER}, 5V supply and level shifter power (LV 3.3V, HV 5V)")
	return "Ultrasonic test done"

def test_ultrasonic():
	run_and_save(run_ultrasonic, "hcsr04")
