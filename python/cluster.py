# Cluster functions - Munge, Slurm, OpenMPI and the libraries they need
# Builds install to /usr/local, which is shared to the nodes over NFS,
# so the server builds once and clients only need their local services set up.

import os
import glob
import shutil
import subprocess
import time
import sysconfig
from pathlib import Path
import python.variables as pvar
from python.utils import confirm, select_item, repo_dir

# Versions - update here (checked December 2026)
SLURM_VER = "26.11.0"
OPENMPI_VER = "5.0.11"   # Current stable series (6.0 is still a release candidate)
HWLOC_VER = "2.16.0"
PMIX_VER = "5.0.11"      # Keep on 5.0.x: OpenMPI 5.0 does not support PMIx 6, and Slurm + OpenMPI must share one PMIx
LLHTTP_VER = "9.5.0"     # Replaces the archived nodejs/http-parser (Slurm needs llhttp >= 9)
JSONC_TAG = "json-c-0.19-20260627"

PREFIX = "/usr/local" # Shared over NFS
SLURM_CONF_DIR = f"{PREFIX}/etc/slurm"
MUNGE_SHARED_KEY = f"{PREFIX}/etc/munge.key"
MUNGE_KEY = "/etc/munge/munge.key"
SLURM_FILES = ["slurm.conf", "cgroup.conf"]

#--------
# Helpers
#--------
def run(cmd, cwd=None):
	"""Run a command (list), return True if it succeeded."""
	print("> " + " ".join(cmd))
	return subprocess.run(cmd, cwd=cwd).returncode == 0

def run_all(cmds, cwd=None):
	"""Run commands in order, stop at the first failure."""
	return all(run(c, cwd) for c in cmds)

def repo_config_dir():
	"""Slurm config files kept in this repo (on the NFS share): <gitlocaldir>/<gitrepo>/slurm"""
	return repo_dir() / "slurm"

def allow_cluster_firewall():
	"""Slurm, srun and OpenMPI use fixed and random ports, so allow all traffic from the cluster subnet."""
	run(["ufw", "allow", "from", pvar.arrconf["subnet"]])

def build_tarball(name, url, srcdir, configure, make_targets=(["make", "-j4"], ["make", "install"])):
	"""Download url, build in the user's home folder, install, clean up. Return True on success."""
	work = Path(pvar.usrpath) / f"build-{name}"
	shutil.rmtree(work, ignore_errors=True)
	work.mkdir()
	tarball = work / url.rsplit("/", 1)[-1]
	ok = run(["wget", "-O", str(tarball), url]) and run(["tar", "-xf", str(tarball)], cwd=work)
	src = work / srcdir
	ok = ok and run_all([configure] + list(make_targets) + [["ldconfig"]], cwd=src)
	shutil.rmtree(work, ignore_errors=True)
	return ok

def build_git(name, url, tag, cmds):
	"""Clone a release tag, build in the user's home folder, install, clean up. Return True on success."""
	work = Path(pvar.usrpath) / f"build-{name}"
	shutil.rmtree(work, ignore_errors=True)
	ok = run(["git", "clone", "--depth", "1", "--branch", tag, url, str(work)]) and run_all(cmds + [["ldconfig"]], cwd=work)
	shutil.rmtree(work, ignore_errors=True)
	return ok

def done(ok, what):
	input(f"{what} {'done' if ok else 'FAILED, see messages above'}, press enter to continue")
	return ok

#-------
# Munge
#-------
def setup_munge_server():
	if os.path.exists(MUNGE_SHARED_KEY) and not confirm("Munge key already exists. Create a new one? (all clients must then run Munge - Client again)"):
		return
	ok = run(["sudo", "-u", "munge", "/usr/sbin/mungekey", "-c", "-b", "1024", "-f", "-v"])
	if ok:
		os.makedirs(os.path.dirname(MUNGE_SHARED_KEY), exist_ok=True)
		shutil.copyfile(MUNGE_KEY, MUNGE_SHARED_KEY) # Share key with the nodes
		os.chmod(MUNGE_SHARED_KEY, 0o600)
		ok = run(["systemctl", "restart", "munge"])
	done(ok, "Munge server setup")

def setup_munge_client():
	if not os.path.exists(MUNGE_SHARED_KEY):
		input(f"{MUNGE_SHARED_KEY} not found - run Munge - Server on the server and check {PREFIX} is NFS mounted, press enter to continue")
		return
	shutil.copyfile(MUNGE_SHARED_KEY, MUNGE_KEY)
	shutil.chown(MUNGE_KEY, user="munge", group="munge")
	os.chmod(MUNGE_KEY, 0o400)
	done(run(["systemctl", "restart", "munge"]), "Munge client setup")

#-----------------------
# Dependencies + plugins
#-----------------------
def install_cluster_deps():
	# libdbus-1-dev + linux-libc-dev (bpf.h) are needed for cgroup v2, zlib for PMIx,
	# python3-numpy on every node that runs Python MPI jobs (e.g. the performance test)
	ok = run(["apt-get", "-y", "install", "libmunge-dev", "libpam-dev", "libreadline-dev", "libmariadb-dev",
		"libevent-dev", "libdbus-1-dev", "linux-libc-dev", "libglib2.0-dev", "zlib1g-dev", "wget", "python3-numpy"])
	done(ok, "Cluster dependencies")

def install_hwloc():
	major_minor = HWLOC_VER.rsplit(".", 1)[0]
	return build_tarball("hwloc",
		f"https://download.open-mpi.org/release/hwloc/v{major_minor}/hwloc-{HWLOC_VER}.tar.gz",
		f"hwloc-{HWLOC_VER}", ["./configure", f"--prefix={PREFIX}"])

def install_pmix():
	return build_tarball("pmix",
		f"https://github.com/openpmix/openpmix/releases/download/v{PMIX_VER}/pmix-{PMIX_VER}.tar.gz",
		f"pmix-{PMIX_VER}", ["./configure", f"--prefix={PREFIX}", f"--with-hwloc={PREFIX}"])

def install_json():
	return build_git("json-c", "https://github.com/json-c/json-c.git", JSONC_TAG, [
		["cmake", "-S", ".", "-B", "build", f"-DCMAKE_INSTALL_PREFIX={PREFIX}", "-DCMAKE_BUILD_TYPE=Release", "-DBUILD_TESTING=OFF"],
		["make", "-C", "build", "-j4"],
		["make", "-C", "build", "install"]])

def install_llhttp():
	return build_git("llhttp", "https://github.com/nodejs/llhttp.git", f"release/v{LLHTTP_VER}", [
		["cmake", "-S", ".", "-B", "build", f"-DCMAKE_INSTALL_PREFIX={PREFIX}", "-DCMAKE_BUILD_TYPE=Release"],
		["make", "-C", "build", "-j4"],
		["make", "-C", "build", "install"]])

def install_server_plugins():
	for name, step in (("hwloc", install_hwloc), ("pmix", install_pmix), ("json-c", install_json), ("llhttp", install_llhttp)):
		print(f"--- Building {name}")
		if not step():
			done(False, f"{name} build")
			return
	done(True, "Server plugins (hwloc, pmix, json-c, llhttp)")

#-------
# Slurm
#-------
def copy_slurm_config():
	src = repo_config_dir()
	missing = [f for f in SLURM_FILES if not (src / f).is_file()]
	if missing:
		print(f"Missing from {src}: {', '.join(missing)}")
		return False
	os.makedirs(SLURM_CONF_DIR, exist_ok=True)
	for f in SLURM_FILES:
		shutil.copyfile(src / f, Path(SLURM_CONF_DIR) / f)
	run(["chown", "-R", "slurm:slurm", SLURM_CONF_DIR])
	return True

def service_active(service):
	return subprocess.run(["systemctl", "is-active", "--quiet", service]).returncode == 0

def update_slurm_config():
	"""Copy slurm.conf + cgroup.conf from the repo to the shared config folder and apply them."""
	if not copy_slurm_config():
		done(False, "Slurm config update")
		return
	print(f"Copied {', '.join(SLURM_FILES)} from {repo_config_dir()} to {SLURM_CONF_DIR}")
	if confirm("Did you add or remove nodes? (needs a restart instead of a reconfigure)"):
		ok = True
		for service in ("slurmctld", "slurmd"):
			if service_active(service):
				ok = run(["systemctl", "restart", service]) and ok
		input("Restart slurmd on every other node now (sudo systemctl restart slurmd), press enter to continue")
		done(ok, "Slurm config update")
	else:
		done(run([f"{PREFIX}/bin/scontrol", "reconfigure"]), "Slurm config update")

def build_slurm():
	return build_tarball("slurm",
		f"https://download.schedmd.com/slurm/slurm-{SLURM_VER}.tar.bz2",
		f"slurm-{SLURM_VER}",
		["./configure", f"--prefix={PREFIX}", f"--sysconfdir={SLURM_CONF_DIR}", f"--with-hwloc={PREFIX}",
			f"--with-pmix={PREFIX}", "--with-munge=/usr", "--enable-pam", f"--with-json={PREFIX}",
			f"--with-llhttp-parser={PREFIX}", "--enable-load-env-no-login", "--enable-cgroupv2",
			"--with-systemdsystemunitdir=/lib/systemd/system"],
		(["make", "-j4"], ["make", "contrib"], ["make", "install"]))

def setup_slurm_service(service, logs):
	"""Install a slurm systemd unit from the repo, enable it and optionally start it."""
	unit = repo_config_dir() / f"{service}.service"
	if not unit.is_file():
		print(f"{unit} not found")
		return False
	os.makedirs("/var/log/slurm", exist_ok=True)
	for log in logs:
		Path("/var/log/slurm", log).touch()
	Path("/etc/default", service).touch()
	shutil.copyfile(unit, f"/lib/systemd/system/{service}.service")
	ok = run_all([["systemctl", "daemon-reload"], ["systemctl", "enable", service]])
	if ok and confirm(f"Start {service} now?"):
		ok = run(["systemctl", "restart", service])
		run(["systemctl", "--no-pager", "status", service])
	return ok

def setup_slurm_dirs():
	# Separate state folders for slurmctld and slurmd (match slurm.conf)
	for d in ("/var/spool/slurm/ctld", "/var/spool/slurm/d", "/var/log/slurm"):
		os.makedirs(d, exist_ok=True)
	run(["chown", "-R", "slurm:slurm", "/var/log/slurm", "/var/spool/slurm"])
	os.chmod("/var/spool/slurm", 0o755)

def check_cgroup_v2():
	"""Slurm is built for cgroup v2 only. Return True if this node is on pure cgroup v2 with the memory controller."""
	try:
		controllers = open("/sys/fs/cgroup/cgroup.controllers").read().split()
	except OSError:
		input("This node is not running cgroup v2 - check cmdline.txt (see setup.py) and reboot, press enter to continue")
		return False
	missing = [c for c in ("cpu", "cpuset", "memory") if c not in controllers]
	if missing:
		input(f"cgroup v2 controllers missing: {', '.join(missing)} - check cmdline.txt has cgroup_enable=memory cgroup_memory=1 and reboot, press enter to continue")
		return False
	return True

def install_slurm_server():
	if not check_cgroup_v2():
		return
	if not copy_slurm_config():
		done(False, "Slurm config copy")
		return
	if not build_slurm():
		done(False, "Slurm build")
		return
	setup_slurm_dirs()
	ok = True
	if confirm("Setup as Head node?"):
		ok = setup_slurm_service("slurmctld", ["slurmctld.log", "slurm_jobacct.log"]) and ok
	if confirm("Setup as Compute node?"): # Head node can also run jobs
		ok = setup_slurm_service("slurmd", ["slurmd.log"]) and ok
	setup_slurm_dirs() # Ownership of any new log files
	allow_cluster_firewall()
	done(ok, "Slurm server install")

def install_slurm_client():
	if not os.path.exists(f"{PREFIX}/sbin/slurmd"):
		input(f"{PREFIX}/sbin/slurmd not found - install Slurm on the server and check {PREFIX} is NFS mounted, press enter to continue")
		return
	if not check_cgroup_v2():
		return
	run(["ldconfig"]) # Pick up shared libraries from NFS
	setup_slurm_dirs()
	ok = setup_slurm_service("slurmd", ["slurmd.log"])
	setup_slurm_dirs()
	allow_cluster_firewall()
	done(ok, "Slurm client install")

#--------------------------------
# Add / remove nodes (run on the head node)
# Edits the live slurm.conf only (not the repo copy), then uses scontrol reconfigure,
# which handles node changes without restarts on Slurm 24.11 and newer.
#--------------------------------
def live_conf():
	return Path(SLURM_CONF_DIR) / "slurm.conf"

def conf_nodes(lines):
	"""Return {nodename: line index} for NodeName= lines."""
	nodes = {}
	for i, line in enumerate(lines):
		if line.strip().startswith("NodeName="):
			nodes[line.split()[0].split("=", 1)[1]] = i
	return nodes

def save_conf(lines):
	conf = live_conf()
	stamp = time.strftime('%Y%m%d-%H%M%S')
	backup, n = conf.with_name(f"slurm.conf.bak-{stamp}"), 1
	while backup.exists(): # Several changes in the same second
		backup, n = conf.with_name(f"slurm.conf.bak-{stamp}-{n}"), n + 1
	shutil.copy2(conf, backup)
	conf.write_text("\n".join(lines) + "\n")
	print(f"Saved {conf} (previous version: {backup.name})")

def ssh_node(node, *cmd):
	"""Run a command on a node as the normal user (uses their SSH keys)."""
	return subprocess.run(["sudo", "-u", pvar.usrname, "ssh", "-o", "BatchMode=yes", "-o", "ConnectTimeout=10", node] + list(cmd),
		capture_output=True, text=True)

def reconfigure():
	return run([f"{PREFIX}/bin/scontrol", "reconfigure"])

def add_slurm_node():
	if not service_active("slurmctld"):
		input("slurmctld is not running here - run this on the head node, press enter to continue")
		return
	node = input("Hostname of node to add: ").strip()
	if not node:
		return
	lines = live_conf().read_text().splitlines()
	nodes = conf_nodes(lines)
	# Get the node's hardware definition from the node itself
	res = ssh_node(node, f"{PREFIX}/sbin/slurmd", "-C")
	nodeline = res.stdout.splitlines()[0].strip() if res.returncode == 0 and res.stdout else ""
	if not nodeline.startswith(f"NodeName={node} "):
		print(res.stderr.strip())
		input(f"Could not get slurmd -C from {node} - check SSH keys and that Install - Slurm - Client was run on it, press enter to continue")
		return
	nodeline += " State=UNKNOWN"
	print(nodeline)
	if node in nodes:
		if lines[nodes[node]].strip() == nodeline:
			input(f"{node} already in slurm.conf, press enter to continue")
			return
		if not confirm(f"{node} already in slurm.conf with different values - replace?"):
			return
		lines[nodes[node]] = nodeline
	else:
		if not confirm(f"Add {node} to slurm.conf?"):
			return
		pos = max(nodes.values()) + 1 if nodes else len(lines)
		lines.insert(pos, nodeline)
	save_conf(lines)
	ok = reconfigure()
	# Start slurmd on the node now that it is in the config
	res = ssh_node(node, "sudo", "systemctl", "restart", "slurmd")
	if res.returncode != 0:
		print(res.stderr.strip())
		print(f"Could not start slurmd on {node} - run there: sudo systemctl restart slurmd")
		ok = False
	time.sleep(3)
	run([f"{PREFIX}/bin/sinfo", "-N", "-n", node])
	done(ok, f"Add {node}")

def list_slurm_nodes():
	"""Show every node Slurm knows about, with state, CPUs, memory and any reason it is down/drained."""
	if not os.path.exists(f"{PREFIX}/bin/sinfo"):
		input(f"{PREFIX}/bin/sinfo not found - install Slurm first, press enter to continue")
		return
	res = subprocess.run([f"{PREFIX}/bin/sinfo", "-N", "-o", "%12N %10T %5c %10m %8O %E"])
	if res.returncode != 0:
		print("sinfo failed - is slurmctld running on the head node?")
	input("press enter to continue")

def user_run(cmd, timeout=180, stdin=None):
	"""Run a command as the normal user (jobs and SSH run as them, not root). Return (ok, stdout)."""
	try:
		res = subprocess.run(["sudo", "-u", pvar.usrname] + cmd, capture_output=True, text=True,
			input=stdin, timeout=timeout)
	except subprocess.TimeoutExpired:
		return False, ""
	return res.returncode == 0, res.stdout

def slurm_nodes():
	"""Return ({node: (state, cpus)}, [usable nodes]) from sinfo, or (None, None) if sinfo fails.
	Usable = responding (no *) and not down/drained, so jobs can run there."""
	ok, out = user_run([f"{PREFIX}/bin/sinfo", "-h", "-N", "-o", "%N %T %c"], timeout=30)
	if not ok:
		return None, None
	info = {}
	for line in out.splitlines():
		name, state, cpus = line.split()
		info[name] = (state, int(cpus))
	usable = [n for n in sorted(info) if not info[n][0].endswith("*")
		and info[n][0].rstrip("~#!%$@^-") in ("idle", "mixed", "allocated", "completing")]
	return info, usable

def test_cluster():
	"""Check every Slurm node: state, Munge, running a job, memory limits and MPI. Run after adding a node."""
	if not os.path.exists(f"{PREFIX}/bin/sinfo"):
		input(f"{PREFIX}/bin/sinfo not found - install Slurm first, press enter to continue")
		return
	info, usable = slurm_nodes()
	if info is None:
		input("sinfo failed - is slurmctld running on the head node? press enter to continue")
		return
	nodes = sorted(info)
	res = {n: {"state": info[n][0]} for n in nodes}
	here = os.uname().nodename
	wait = "--immediate=30" # Fail instead of waiting if nodes are busy or not responding
	# 1. Munge: a credential made here must decode on each node
	print("Testing Munge...")
	cred = subprocess.run(["munge", "-n"], capture_output=True, text=True).stdout
	for n in nodes:
		if n == here:
			ok, out = user_run(["unmunge"], timeout=20, stdin=cred)
		else:
			ok, out = user_run(["ssh", "-o", "BatchMode=yes", "-o", "ConnectTimeout=10", n, "unmunge"], timeout=30, stdin=cred)
		res[n]["munge"] = "Success" in out
	if usable:
		srun = [f"{PREFIX}/bin/srun", wait, "-w", ",".join(usable), "-N", str(len(usable))]
		# 2. A job runs on every node
		print("Testing jobs...")
		ok, out = user_run(srun + ["hostname"])
		for n in usable:
			res[n]["job"] = n in out.split()
		# 3. Memory limit enforced (cgroup v2): a 100 MB job sees 104857600
		print("Testing memory limits...")
		for n in usable:
			ok, out = user_run([f"{PREFIX}/bin/srun", wait, "-w", n, "--mem=100M", "bash", "-c",
				"cat /sys/fs/cgroup$(dirname $(cut -d: -f3 /proc/self/cgroup))/memory.max"], timeout=90)
			res[n]["memory"] = out.strip() == "104857600"
		# 4. MPI across all nodes: one rank per node, all in one job
		print("Testing MPI...")
		ok, out = user_run(srun + ["--ntasks-per-node=1", "python3", "-m", "mpi4py.bench", "helloworld"])
		for n in usable:
			res[n]["mpi"] = f"of {len(usable)} on {n}." in out
	# Results
	cols = ["munge", "job", "memory", "mpi"]
	print(f"\n{'NODE':12} {'STATE':12} " + " ".join(f"{c.upper():7}" for c in cols))
	allok = True
	for n in nodes:
		cells = []
		for c in cols:
			if c not in res[n]:
				cells.append("-")
				allok = False
			else:
				cells.append("ok" if res[n][c] else "FAIL")
				allok = allok and res[n][c]
		print(f"{n:12} {res[n]['state']:12} " + " ".join(f"{x:7}" for x in cells))
	skipped = [n for n in nodes if n not in usable]
	if skipped:
		print(f"Not tested with jobs (down, drained or not responding): {', '.join(skipped)}")
	done(allok, "Cluster test")

def parse_result(out):
	"""Read the RESULT line printed by mc_pi.py into a dict, or None."""
	for line in out.splitlines():
		if line.startswith("RESULT "):
			return dict(kv.split("=", 1) for kv in line.split()[1:])
	return None

def test_performance():
	"""Monte Carlo estimate of Pi: run on each node alone, then on all nodes at once, and compare."""
	if not os.path.exists(f"{PREFIX}/bin/srun"):
		input(f"{PREFIX}/bin/srun not found - install Slurm first, press enter to continue")
		return
	info, usable = slurm_nodes()
	if info is None:
		input("sinfo failed - is slurmctld running on the head node? press enter to continue")
		return
	if not usable:
		input("No nodes available for jobs, press enter to continue")
		return
	script = repo_dir() / "python" / "mc_pi.py" # On the NFS share, so every node can read it
	wait = "--immediate=30"
	allnodes = ["-w", ",".join(usable), "-N", str(len(usable))]
	# numpy and mpi4py must import on every node
	ok, out = user_run([f"{PREFIX}/bin/srun", wait] + allnodes + ["--ntasks-per-node=1", "python3", "-c",
		"import socket, numpy, mpi4py; print(socket.gethostname())"], timeout=120)
	missing = [n for n in usable if n not in out.split()]
	if missing:
		input(f"numpy or mpi4py not available on: {', '.join(missing)} (install python3-numpy there), press enter to continue")
		return
	val = input("Samples per process in millions (enter for 50): ").strip() or "50"
	if not val.isdigit() or int(val) < 1:
		input("Not a valid number, press enter to continue")
		return
	samples = str(int(val) * 1_000_000)
	# 1. Each node on its own, one process per CPU
	rows = []
	for n in usable:
		print(f"Running on {n} ({info[n][1]} processes)...")
		ok, out = user_run([f"{PREFIX}/bin/srun", wait, "-w", n, "-N", "1", "-n", str(info[n][1]),
			"python3", str(script), samples], timeout=900)
		rows.append((n, parse_result(out)))
	# 2. All nodes together, one process per CPU on every node
	procs = sum(info[n][1] for n in usable)
	print(f"Running on all {len(usable)} nodes ({procs} processes)...")
	ok, out = user_run([f"{PREFIX}/bin/srun", wait] + allnodes + ["-n", str(procs), "python3", str(script), samples], timeout=900)
	rows.append((f"ALL ({len(usable)})", parse_result(out)))
	# Results
	print(f"\n{'RUN':12} {'PROCS':>5} {'SAMPLES':>10} {'TIME s':>8} {'M/s':>8}  {'PI':10} {'ERROR':>8}")
	for name, r in rows:
		if r is None:
			print(f"{name:12} FAILED")
			continue
		print(f"{name:12} {r['procs']:>5} {int(r['samples']) // 1_000_000:>9}M {float(r['seconds']):>8.2f} "
			f"{float(r['rate']):>8.1f}  {r['pi']:10} {r['error']:>8}")
	single = [r for _, r in rows[:-1] if r]
	total = rows[-1][1]
	if total and len(single) == len(rows) - 1:
		rate = float(total["rate"])
		print(f"\nCluster speed vs sum of single-node speeds: {rate / sum(float(r['rate']) for r in single) * 100:.0f}%")
		# Every process gets the same work, so all processes wait for the slowest node's processes
		paced = int(total["procs"]) * min(float(r["rate"]) / int(r["procs"]) for r in single)
		print(f"Cluster speed vs slowest node's pace:       {rate / paced * 100:.0f}%")
		print("(The second figure near 100% means MPI and the network add little overhead.")
		print(" A gap between the two figures is time fast nodes spend waiting for the slowest one.)")
	done(all(r for _, r in rows), "Performance test")

def remove_slurm_node():
	if not service_active("slurmctld"):
		input("slurmctld is not running here - run this on the head node, press enter to continue")
		return
	lines = live_conf().read_text().splitlines()
	nodes = conf_nodes(lines)
	node = select_item(sorted(nodes), "node to remove")
	if node is None:
		return
	if node == os.uname().nodename and not confirm(f"{node} is this head node - remove it as a compute node?"):
		return
	partitions = [l for l in lines if l.strip().startswith("PartitionName=") and node in l]
	if partitions:
		print("This node is named in a partition line - edit it after removal:")
		print("\n".join(partitions))
	if not confirm(f"Drain and remove {node}?"):
		return
	# Drain: no new jobs, wait for running ones to finish
	run([f"{PREFIX}/bin/scontrol", "update", f"nodename={node}", "state=drain", "reason=removing node"])
	while True:
		jobs = subprocess.run([f"{PREFIX}/bin/squeue", "-h", "-w", node], capture_output=True, text=True).stdout.strip()
		if not jobs:
			break
		print(jobs)
		if not confirm(f"Jobs still running on {node} - wait and check again? (N cancels the removal, node stays drained)"):
			input(f"Removal cancelled - to undo the drain: scontrol update nodename={node} state=resume, press enter to continue")
			return
	# Stop slurmd on the node so it does not keep trying to register
	if node != os.uname().nodename:
		res = ssh_node(node, "sudo", "systemctl", "disable", "--now", "slurmd")
		if res.returncode != 0:
			print(f"Could not stop slurmd on {node} (offline?) - if it comes back, run there: sudo systemctl disable --now slurmd")
	else:
		run(["systemctl", "disable", "--now", "slurmd"])
	del lines[nodes[node]]
	save_conf(lines)
	ok = reconfigure()
	run([f"{PREFIX}/bin/sinfo"])
	done(ok, f"Remove {node}")

#---------
# OpenMPI
#---------
def install_openmpi_server():
	major_minor = OPENMPI_VER.rsplit(".", 1)[0]
	ok = build_tarball("openmpi",
		f"https://download.open-mpi.org/release/open-mpi/v{major_minor}/openmpi-{OPENMPI_VER}.tar.gz",
		f"openmpi-{OPENMPI_VER}",
		["./configure", f"--prefix={PREFIX}", "--with-slurm", f"--with-hwloc={PREFIX}", f"--with-pmix={PREFIX}"])
	if ok:
		run([f"{PREFIX}/bin/mpirun", "--version"])
	done(ok, "OpenMPI server install")

def install_mpi4py_server():
	venv = Path(pvar.usrpath) / ".venv"
	if not (venv / "bin" / "pip").exists():
		input(f"Python virtual environment {venv} not found, press enter to continue")
		return
	# Install as the user so the venv stays owned by them
	if not run(["sudo", "-u", pvar.usrname, "env", f"PATH={PREFIX}/bin:/usr/bin:/bin", str(venv / "bin" / "pip"), "install", "mpi4py"]):
		done(False, "mpi4py install")
		return
	# Make available to all nodes via the shared /usr/local
	pyver = sysconfig.get_python_version()
	src = venv / "lib" / f"python{pyver}" / "site-packages"
	dest = Path(PREFIX) / "lib" / f"python{pyver}" / "dist-packages"
	dest.mkdir(parents=True, exist_ok=True)
	if not (src / "mpi4py").is_dir():
		input(f"mpi4py not in {src} (pip may have found an existing shared copy), press enter to continue")
		return
	items = [src / "mpi4py"] + [Path(p) for p in glob.glob(str(src / "mpi4py-*-info"))]
	for item in items:
		target = dest / item.name
		shutil.rmtree(target, ignore_errors=True)
		shutil.copytree(item, target)
	done(True, f"mpi4py install (shared in {dest})")
