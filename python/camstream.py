#!/usr/bin/env python3
"""Camera web stream - every local camera in its own panel on one web page.

With a Hailo-8/8L fitted, one process opens the Hailo once and runs YOLOv8 object detection
on every camera in turn (separate rpicam processes can't share the Hailo).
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
					for label, (x0, y0, x1, y1), score in self.detector.detect(lores, w, h):
						cv2.rectangle(main, (x0, y0), (x1, y1), (0, 255, 0), 2)
						cv2.putText(main, f"{label} {int(score * 100)}%", (x0 + 4, max(y0 - 6, 16)),
							cv2.FONT_HERSHEY_SIMPLEX, 0.6, (0, 255, 0), 2, cv2.LINE_AA)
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

#---------------
# Web page
#---------------
PAGE = """<!DOCTYPE html>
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
				info = {"host": host, "cameras": [{"id": i, "label": s.cam["label"], "sensor": s.cam.get("sensor", ""),
					"mode": s.status if s.running or s.status.startswith(("stopped", "failed")) else "stopped",
					"ok": s.running} for i, s in streams.items()]}
				self.send_body("application/json", json.dumps(info).encode())
			elif self.path.startswith("/cam/") and self.path.endswith(".mjpg") and self.path[5:-5] in streams:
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
	ap.add_argument("--hosts", default="", help="Other nodes' camera pages to show too, comma separated host:port")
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

	hosts = [h.strip() for h in args.hosts.split(",") if h.strip()]
	page = (PAGE % {"host": host, "hosts": json.dumps(hosts)}).encode()
	server = None
	try:
		server = ThreadingHTTPServer(("", args.port), make_handler(streams, page, host))
		server.daemon_threads = True
		threading.Thread(target=server.serve_forever, daemon=True).start()
		print(f"Streaming on port {args.port}. Ctrl+C stops", flush=True)
		while any(s.running for s in streams.values()):
			time.sleep(0.5)
		print("All cameras stopped", flush=True)
	except KeyboardInterrupt:
		print("Stopped", flush=True)
	except OSError as e:
		print(f"Could not start web server on port {args.port} - {e}", flush=True)
	finally:
		for s in streams.values():
			s.stop()
		if detector:
			detector.close()
		if server:
			server.shutdown()
			server.server_close()

if __name__ == "__main__":
	main()
