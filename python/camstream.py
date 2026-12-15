#!/usr/bin/env python3
"""Camera web stream - every camera in its own panel on one web page.

Local cameras are opened with Picamera2. Cameras on other nodes (--hosts, from camhosts= in custom.conf)
are fetched from those nodes' own camera pages and served again from this page, so a browser only
needs to reach this node.
With a Hailo-8/8L fitted, one process opens the Hailo once and runs YOLOv8 object detection on every
camera in turn, local and remote (separate rpicam processes can't share the Hailo). A remote camera
that is already detected on its own node is passed through as it is.
Without a Hailo, or with --no-detect, the cameras are streamed as they are.

Normally started from the setup menu (Hardware > Camera - Web stream). Can also be run directly:
  python3 camstream.py --cams '[{"id": "front", "label": "Front", "path": "/base/...", "index": 0, "rotation": 180}]'
"""
import argparse
import json
import os
import signal
import threading
import time
import urllib.request
from http.server import ThreadingHTTPServer, BaseHTTPRequestHandler

YOLO_JSON = "/usr/share/rpi-camera-assets/hailo_yolov8_inference.json" # rpicam-apps' YOLOv8 demo settings
COCO = ["person", "bicycle", "car", "motorcycle", "airplane", "bus", "train", "truck", "boat", "traffic light",
	"fire hydrant", "stop sign", "parking meter", "bench", "bird", "cat", "dog", "horse", "sheep", "cow",
	"elephant", "bear", "zebra", "giraffe", "backpack", "umbrella", "handbag", "tie", "suitcase", "frisbee",
	"skis", "snowboard", "sports ball", "kite", "baseball bat", "baseball glove", "skateboard", "surfboard",
	"tennis racket", "bottle", "wine glass", "cup", "fork", "knife", "spoon", "bowl", "banana", "apple",
	"sandwich", "orange", "broccoli", "carrot", "hot dog", "pizza", "donut", "cake", "chair", "couch",
	"potted plant", "bed", "dining table", "toilet", "tv", "laptop", "mouse", "remote", "keyboard", "cell phone",
	"microwave", "oven", "toaster", "sink", "refrigerator", "book", "clock", "vase", "scissors", "teddy bear",
	"hair drier", "toothbrush"]

#---------------
# Hailo object detection
#---------------
def hailo_model():
	"""Model file, score threshold and max detections - the same ones rpicam-apps' YOLOv8 demo uses."""
	from picamera2.devices import hailo_architecture
	arch = hailo_architecture()
	key = {"HAILO8": "hef_file_8", "HAILO8L": "hef_file_8L"}.get(arch)
	if key is None:
		raise RuntimeError(f"Hailo architecture {arch} not supported here (Hailo-8 / 8L only)")
	try:
		with open(YOLO_JSON) as f:
			cfg = json.load(f)["hailo_yolo_inference"]
	except (OSError, KeyError, ValueError):
		cfg = {}
	hef = cfg.get(key, "/usr/share/hailo-models/" + ("yolov8s_h8.hef" if arch == "HAILO8" else "yolov8s_h8l.hef"))
	return hef, cfg.get("threshold", 0.4), cfg.get("max_detections", 20)

class Detector:
	"""One Hailo model shared by all cameras; a lock makes the cameras take turns."""
	def __init__(self, hef, threshold, max_detections):
		from picamera2.devices import Hailo
		self.hailo = Hailo(hef)
		self.h, self.w = self.hailo.get_input_shape()[:2]
		self.threshold = threshold
		self.max_detections = max_detections
		self.name = os.path.basename(hef).split("_")[0] # e.g. yolov8s
		self.lock = threading.Lock()

	def detect(self, frame, w, h):
		"""Return [(label, (x0, y0, x1, y1), score)] scaled to a w x h image, best first."""
		with self.lock:
			out = self.hailo.run(frame)
		found = []
		for class_id, dets in enumerate(out): # HailoRT NMS output: one list of boxes per class
			for d in dets:
				score = float(d[4])
				if score >= self.threshold:
					y0, x0, y1, x1 = d[:4]
					label = COCO[class_id] if class_id < len(COCO) else str(class_id)
					found.append((label, (int(x0 * w), int(y0 * h), int(x1 * w), int(y1 * h)), score))
		found.sort(key=lambda f: -f[2])
		return found[:self.max_detections]

	def close(self):
		self.hailo.close()

def draw_detections(img, detections):
	"""Draw boxes and labels on a BGR image."""
	import cv2
	for label, (x0, y0, x1, y1), score in detections:
		cv2.rectangle(img, (x0, y0), (x1, y1), (0, 255, 0), 2)
		cv2.putText(img, f"{label} {int(score * 100)}%", (x0 + 4, max(y0 - 6, 16)),
			cv2.FONT_HERSHEY_SIMPLEX, 0.6, (0, 255, 0), 2, cv2.LINE_AA)

#---------------
# Cameras
#---------------
class Camera:
	"""One camera: capture, detect, draw, JPEG encode; keeps the newest frame for any number of viewers."""
	def __init__(self, cam, detector, size=(1280, 720), fps=15):
		self.cam, self.detector, self.size, self.fps = cam, detector, size, fps
		self.cond = threading.Condition()
		self.frame, self.n = None, 0
		self.status = "starting"
		self.running = False
		self.picam2 = None
		self.host = os.uname().nodename

	@property
	def ok(self):
		return self.running

	def start(self):
		from picamera2 import Picamera2
		from libcamera import Transform
		# Match by libcamera camera id (device tree path) so the right camera is opened
		info = Picamera2.global_camera_info()
		num = next((c["Num"] for c in info if c.get("Id") == self.cam.get("path")), self.cam["index"])
		self.picam2 = Picamera2(num)
		flip = self.cam.get("rotation", 0) == 180
		kwargs = {"main": {"size": self.size, "format": "RGB888"}, "transform": Transform(hflip=flip, vflip=flip),
			"controls": {"FrameRate": self.fps}}
		if self.detector: # Small second stream at the model's input size, for detection
			kwargs["lores"] = {"size": (self.detector.w, self.detector.h), "format": "RGB888"}
		self.picam2.configure(self.picam2.create_video_configuration(**kwargs))
		self.picam2.start()
		self.running = True
		self.status = f"{self.detector.name} object detection" if self.detector else "stream (no detection)"
		threading.Thread(target=self._loop, daemon=True).start()

	def _loop(self):
		import cv2
		import numpy as np
		try:
			while self.running:
				req = self.picam2.capture_request()
				try:
					main = np.ascontiguousarray(req.make_array("main"))
					lores = req.make_array("lores") if self.detector else None
				finally:
					req.release()
				if self.detector:
					h, w = main.shape[:2]
					draw_detections(main, self.detector.detect(lores, w, h))
				ok, jpg = cv2.imencode(".jpg", main, [cv2.IMWRITE_JPEG_QUALITY, 80])
				if ok:
					with self.cond:
						self.frame, self.n = jpg.tobytes(), self.n + 1
						self.cond.notify_all()
		except Exception as e:
			if self.running:
				self.status = f"stopped: {e}"
				print(f"{self.cam['label']} stopped - {e}", flush=True)
			self.running = False

	def stop(self):
		self.running = False
		if self.picam2:
			try:
				self.picam2.stop()
				self.picam2.close()
			except Exception:
				pass

class RemoteCamera:
	"""A camera on another node: its stream is fetched from that node's camera page, run through this
	node's Hailo (unless that node already does detection), and served again from this page."""
	def __init__(self, url_base, node, info, detector):
		self.url = f"{url_base}/cam/{info['id']}.mjpg"
		self.node = node
		self.host = node
		self.cam = {"label": info.get("label", info["id"]), "sensor": info.get("sensor", "")}
		self.remote_mode = info.get("mode", "")
		# Detect here unless the node already did (its frames already have boxes drawn on)
		already = info.get("detected", "object detection" in self.remote_mode)
		self.detector = detector if detector and not already else None
		self.cond = threading.Condition() # Frames served from here
		self.frame, self.n = None, 0
		self.raw_cond = threading.Condition() # Newest frame fetched from the node
		self.raw, self.raw_n = None, 0
		self.running = True # Served for as long as this page runs, reconnecting as needed
		self.link_up = False # Set only by the fetch thread, so a frame finishing late can't undo a lost link
		self.problem = "connecting"

	@property
	def ok(self):
		return self.link_up and self.n > 0

	@property
	def status(self):
		if not self.link_up:
			return f"waiting for {self.node} ({self.problem}) - retrying"
		if self.detector:
			return f"{self.detector.name} object detection on {os.uname().nodename}"
		return self.remote_mode or "stream"

	def start(self):
		threading.Thread(target=self._fetch, daemon=True).start()
		threading.Thread(target=self._process, daemon=True).start()

	def _fetch(self):
		"""Read the node's MJPEG stream and keep only the newest JPEG, so a slow Hailo never builds up a lag."""
		while self.running:
			try:
				with urllib.request.urlopen(self.url, timeout=10) as r:
					self.link_up = True
					buf = b""
					while self.running:
						chunk = r.read1(65536)
						if not chunk:
							break
						buf += chunk
						while True:
							start = buf.find(b"\xff\xd8")
							end = buf.find(b"\xff\xd9", start + 2) if start >= 0 else -1
							if end < 0:
								buf = buf[start:] if start > 0 else buf
								break
							with self.raw_cond:
								self.raw, self.raw_n = buf[start:end + 2], self.raw_n + 1
								self.raw_cond.notify_all()
							buf = buf[end + 2:]
				reason = "stream ended"
			except Exception as e:
				reason = str(getattr(e, "reason", e))
			self.link_up = False
			self.problem = reason
			if self.running:
				time.sleep(5)

	def _process(self):
		import cv2
		import numpy as np
		seen = 0
		while self.running:
			with self.raw_cond:
				if not self.raw_cond.wait_for(lambda: self.raw_n != seen, timeout=5):
					continue
				jpg, seen = self.raw, self.raw_n
			if self.detector:
				img = cv2.imdecode(np.frombuffer(jpg, np.uint8), cv2.IMREAD_COLOR)
				if img is None:
					continue
				h, w = img.shape[:2]
				small = cv2.resize(img, (self.detector.w, self.detector.h), interpolation=cv2.INTER_AREA)
				draw_detections(img, self.detector.detect(small, w, h))
				ok, enc = cv2.imencode(".jpg", img, [cv2.IMWRITE_JPEG_QUALITY, 80])
				if not ok:
					continue
				jpg = enc.tobytes()
			with self.cond:
				self.frame, self.n = jpg, self.n + 1
				self.cond.notify_all()

	def stop(self):
		self.running = False

class Waiting:
	"""Panel for a node that hasn't answered yet; replaced by its cameras once it does."""
	def __init__(self, node, status):
		self.host, self.cam, self.status = node, {"label": "cameras", "sensor": ""}, status
		self.running, self.cond, self.frame, self.n = False, threading.Condition(), None, 0

	@property
	def ok(self):
		return False

	def stop(self):
		pass

def watch_node(hostport, streams, lock, detector, stop):
	"""Find another node's cameras through its /cameras.json, add them to this page, and keep checking
	for new ones (the node's stream may start later, or gain a camera)."""
	node = hostport.split(":")[0]
	base = f"http://{hostport}"
	wait_id = f"waiting-{hostport}"
	mine = set() # Panels this node has added
	while not stop.is_set():
		try:
			with urllib.request.urlopen(f"{base}/cameras.json", timeout=5) as r:
				info = json.load(r)
			name = info.get("host", node)
			with lock:
				streams.pop(wait_id, None)
				for c in info.get("cameras", []):
					sid = f"{name}-{c['id']}"
					if sid not in streams:
						rc = RemoteCamera(base, name, c, detector)
						streams[sid] = rc
						mine.add(sid)
						rc.start()
						how = "detection here" if rc.detector else (rc.remote_mode or "stream")
						print(f"  {name} - {rc.cam['label']} ({rc.cam['sensor']}): added, {how}", flush=True)
			stop.wait(30)
		except Exception as e:
			reason = str(getattr(e, "reason", e))
			with lock:
				if not mine: # Never answered yet: show a panel saying so (cameras already added keep retrying themselves)
					streams[wait_id] = Waiting(node, f"no answer from {hostport} ({reason}) - is Camera - Web stream running there?")
			stop.wait(10)

#---------------
# Web page
#---------------
PAGE = """<!DOCTYPE html>
<html><head><meta charset="utf-8"><title>Cameras - %(host)s</title>
<style>
body{margin:0;background:#111;color:#ccc;font-family:sans-serif}
header{padding:6px 10px;font-size:14px}
#grid{display:grid;grid-template-columns:repeat(3,minmax(0,1fr));gap:6px;padding:6px}
@media (max-width:700px){#grid{grid-template-columns:1fr}} /* Phones: one column */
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
const grid = document.getElementById("grid");
const full = document.getElementById("full"), fullimg = document.getElementById("fullimg");
const tiles = {};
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
function update() { // Every camera, local or from another node, is served from this page
	fetch("/cameras.json").then(r => r.json()).then(j => {
		const ids = new Set();
		j.cameras.forEach(c => {
			ids.add(c.id);
			let t = tiles[c.id];
			if (!t) {
				t = tiles[c.id] = {div: document.createElement("div"), img: null};
				t.div.className = "tile";
				t.div.innerHTML = "<p></p><div class='err'></div>";
				t.div.onclick = () => { if (t.img) openFull(t.img.src, t.title); };
				grid.appendChild(t.div);
			}
			t.title = c.host + " - " + c.label + (c.sensor ? " (" + c.sensor + ")" : "") + " - " + c.mode;
			t.div.querySelector("p").textContent = t.title;
			const err = t.div.querySelector(".err");
			if (c.ok && !t.img) {
				t.img = document.createElement("img");
				t.img.src = "/cam/" + c.id + ".mjpg";
				t.div.appendChild(t.img);
			}
			err.textContent = c.ok ? "" : c.mode;
			err.style.display = c.ok ? "none" : "block";
		});
		for (const id in tiles) if (!ids.has(id)) { tiles[id].div.remove(); delete tiles[id]; }
	}).catch(() => {});
}
update();
setInterval(update, 5000);
</script></body></html>"""

def make_handler(streams, page, host):
	class Handler(BaseHTTPRequestHandler):
		def log_message(self, *args): # Keep the terminal quiet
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
				cams = []
				for i, s in list(streams.items()):
					mode = s.status
					if isinstance(s, Camera) and not s.running and not mode.startswith(("stopped", "failed")):
						mode = "stopped"
					cams.append({"id": i, "host": s.host, "label": s.cam["label"], "sensor": s.cam.get("sensor", ""),
						"mode": mode, "ok": s.ok, "detected": bool(getattr(s, "detector", None))})
				info = {"host": host, "cameras": cams}
				self.send_body("application/json", json.dumps(info).encode())
			elif self.path.startswith("/cam/") and self.path.endswith(".mjpg") and self.path[5:-5] in streams \
				and not isinstance(streams[self.path[5:-5]], Waiting):
				s = streams[self.path[5:-5]]
				self.send_response(200)
				self.send_header("Cache-Control", "no-cache")
				self.send_header("Content-Type", "multipart/x-mixed-replace; boundary=frame")
				self.end_headers()
				seen = 0
				try:
					while s.running:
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
	return Handler

#---------------
# Main
#---------------
def stop_signal(*args):
	raise KeyboardInterrupt

def main():
	ap = argparse.ArgumentParser(description="Stream every camera to one web page, with Hailo object detection if fitted")
	ap.add_argument("--cams", required=True, help="JSON list of cameras: id, label, sensor, path, index, rotation")
	ap.add_argument("--port", type=int, default=8000)
	ap.add_argument("--hosts", default="", help="Other nodes whose cameras to include, comma separated host[:port]")
	ap.add_argument("--no-detect", action="store_true", help="Don't use the Hailo")
	args = ap.parse_args()
	host = os.uname().nodename
	cams = json.loads(args.cams)
	try: # Check before starting cameras, so a broken OpenCV install is reported clearly
		import cv2
		import numpy
	except ImportError as e:
		print(f"OpenCV (cv2) does not load - {e}. Run OpenCV > c (Client) from the main menu.", flush=True)
		return
	# Ctrl+C or the menu stopping us: finish cleanly so the cameras and Hailo are released
	signal.signal(signal.SIGTERM, stop_signal)

	detector = None
	if not args.no_detect and os.path.exists("/dev/hailo0"):
		try:
			hef, threshold, max_det = hailo_model()
			detector = Detector(hef, threshold, max_det)
			print(f"Hailo: {hef} (score {threshold}, up to {max_det} objects per frame)", flush=True)
		except Exception as e:
			print(f"Hailo not used - {e}", flush=True)
	streams = {c["id"]: Camera(c, detector) for c in cams}
	for s in streams.values():
		try:
			s.start()
		except Exception as e:
			s.status = f"failed: {e}"
		print(f"  {s.cam['label']} ({s.cam.get('sensor', '')}): {s.status}", flush=True)

	hosts = [h if ":" in h else f"{h}:8000" for h in (h.strip() for h in args.hosts.split(",")) if h]
	page = (PAGE % {"host": host}).encode()
	lock = threading.Lock()
	stop = threading.Event()
	server = None
	try:
		server = ThreadingHTTPServer(("", args.port), make_handler(streams, page, host))
		server.daemon_threads = True
		threading.Thread(target=server.serve_forever, daemon=True).start()
		for h in hosts:
			threading.Thread(target=watch_node, args=(h, streams, lock, detector, stop), daemon=True).start()
		if hosts:
			print(f"Including cameras from {', '.join(hosts)}" + (" (detection on this node's Hailo)" if detector else ""), flush=True)
		print(f"Streaming on port {args.port}. Ctrl+C stops", flush=True)
		local = [s for s in streams.values() if isinstance(s, Camera)]
		while hosts or any(s.running for s in local): # With other nodes, keep serving until Ctrl+C
			time.sleep(0.5)
		print("All cameras stopped", flush=True)
	except KeyboardInterrupt:
		print("Stopped", flush=True)
	except OSError as e:
		print(f"Could not start web server on port {args.port} - {e}", flush=True)
	finally:
		stop.set()
		for s in list(streams.values()):
			s.stop()
		if detector:
			detector.close()
		if server:
			server.shutdown()
			server.server_close()

if __name__ == "__main__":
	main()
