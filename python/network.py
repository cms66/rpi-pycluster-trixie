# Network functions
# TODO - update NFS firewall rule

import os
import subprocess
import python.variables as pvar
import python.general as pgen
import python.hostsync as phst
from python.utils import confirm, repo_dir

def create_user_ssh_keys():
	# Create keys for user
	os.system("sudo -u " + pvar.usrname + " ssh-keygen -t ed25519 -f /home/" + pvar.usrname + "/.ssh/id_ed25519 -P ''")
	os.system("echo 'HostKey /home/" + pvar.usrname + "/.ssh/id_ed25519' >> /etc/ssh/sshd_config")
	os.system("systemctl restart ssh")
	input("SSH key setup done - press enter to continue")

def copy_user_ssh_keys():
	remnode = input("Remote node: ")
	os.system("sudo -u " + pvar.usrname + " ssh-copy-id -i /home/" + pvar.usrname + "/.ssh/id_ed25519 " + pvar.usrname + "@" + remnode)
	input("SSH key copied to " + remnode + " - press enter to continue")

def delete_node_from_known_hosts():
	remnode = input("Remote node: ")
	os.system("sudo -u " + pvar.usrname + " ssh-keygen -f /home/" + pvar.usrname + "/.ssh/known_hosts -R " + remnode)
	input(remnode + " removed from known hosts - press enter to continue")

def install_nfs_server():
	os.system("apt-get -y install nfs-kernel-server")
	with open("/etc/default/nfs-kernel-server", "a") as f:
		f.write("RPCMOUNTDOPTS='--manage-gids -N 2 -N 3'\n")
		f.write("RPCNFSDOPTS='-N 2 -N 3'\n")
	os.system("ufw allow from " + pvar.arrconf["subnet"] + " to any port 2049 proto tcp")
	input("NFS server install done - press enter to continue")

def reload_exports():
	"""Make the NFS server re-read /etc/exports (daemon-reload does not do this)."""
	if subprocess.run(["exportfs", "-ra"]).returncode == 0:
		subprocess.run(["exportfs", "-v"])
	else:
		print("exportfs -ra failed, check /etc/exports")

def add_nfs_export():
	# Check export type + location
	usropt = input("System or Data export? (s/d): ").lower() 
	if usropt == "s": # System export
		defdir = pvar.arrconf['defsysdir'].strip()
	elif usropt == "d": # Data export
		defdir = pvar.arrconf['defdatadir'].strip()
	else:
		input("Invalid entry - press enter to continue")
		return
	usrdir = input(f"Path of directory to be shared, press enter for default = {defdir}: ")
	nfsdir = defdir if usrdir <= "" else usrdir
	# Check exports + add entry
	exp = pgen.check_file("/etc/exports", nfsdir)
	if exp == "NOTEXT": # Add entry
		snet = pvar.arrconf['subnet'].strip()
		with open("/etc/exports", "a") as f:
			f.write(f"{nfsdir} {snet}(rw,sync,no_subtree_check,no_root_squash)\n")
		reload_exports()
		input("Export created - press enter to continue")
	elif exp == "TEXT":
		reload_exports() # Make sure existing entries are active
		input("Export exists - press enter to continue")
	elif exp == "NOFILE":
		input("File not found - press enter to continue")


def add_nfs_remote():
	remnode = input("Remote node: ")
	usropt = input("System mount or Data mount? (s/d): ").lower()
	if usropt == "s": # System mount
		defdir = pvar.arrconf['defsysdir'].strip()
	elif usropt == "d": # Data mount
		defdir = pvar.arrconf['defdatadir'].strip()
	else:
		input("Invalid entry - press enter to continue")
		return
	usrdir = input(f"Path of directory to be mounted, press enter for default = {defdir}: ")
	nfsdir = defdir if usrdir <= "" else usrdir
	# Check fstab + add entry
	mnt = pgen.check_file("/etc/fstab", nfsdir)
	if mnt == "NOTEXT": # Add entry
		with open("/etc/fstab", "a") as f:
			f.write(f"{remnode}:{nfsdir} {nfsdir}    nfs4 rw,relatime,rsize=32768,wsize=32768,namlen=255,hard,proto=tcp,timeo=600,retrans=2,sec=sys,local_lock=none 0 0\n")
		print("Mount added to /etc/fstab")
	elif mnt == "TEXT":
		print("Mount exists in /etc/fstab")
	elif mnt == "NOFILE":
		input("File not found - press enter to continue")
		return
	# Mount now instead of waiting for a reboot
	os.makedirs(nfsdir, exist_ok=True)
	subprocess.run(["systemctl", "daemon-reload"])
	if subprocess.run(["mountpoint", "-q", nfsdir]).returncode == 0:
		input(f"{nfsdir} already mounted - press enter to continue")
	elif subprocess.run(["mount", nfsdir]).returncode == 0:
		input(f"{remnode}:{nfsdir} mounted on {nfsdir} - press enter to continue")
	else:
		input(f"Mount failed - on {remnode} check 'sudo exportfs -v' lists {nfsdir} - press enter to continue")

#---------------
# Hosts - one master hosts.txt on the shared data folder, rebuilt into /etc/hosts on each node
#---------------
def master_hosts():
	return os.path.join(pvar.arrconf.get("defdatadir", "/data/current").strip(), "hosts.txt")

def edit_master_hosts():
	"""Edit the master hosts.txt (created from this node's /boot/firmware/hosts.txt the first time),
	check it, then offer to update every node."""
	master = master_hosts()
	if not os.path.isfile(master):
		src = phst.BOOT_COPY
		if os.path.isfile(src) and confirm(f"{master} doesn't exist yet - create it from this node's {src}?"):
			with open(src) as fin, open(master, "w") as fout:
				fout.write(fin.read())
		elif not confirm(f"Create an empty {master}?"):
			return
		else:
			with open(master, "w") as fout:
				fout.write("# Cluster nodes, one per line: IP name name.local\n# 192.168.0.1   pinode-1  pinode-1.local\n")
		os.chown(master, pvar.usrid, pvar.usrid)
	os.system(f"nano {master}")
	entries, problems = phst.read_master(master)
	print(f"{master}: {len(entries)} node(s)")
	for p in problems:
		print(f"  {p}")
	if entries and confirm("Update /etc/hosts on all nodes now?"):
		update_hosts_all()
	else:
		input("Press enter to continue")

def update_hosts_node():
	"""Rebuild this node's /etc/hosts (and /boot/firmware/hosts.txt) from the master."""
	ok, msg = phst.sync(master_hosts())
	print(msg)
	input("Press enter to continue")

def update_hosts_all():
	"""Rebuild /etc/hosts on this node, then on every node in the master, over SSH."""
	master = master_hosts()
	if not os.path.isfile(master):
		input(f"{master} not found - use Hosts - Edit master first, press enter to continue")
		return
	ok, msg = phst.sync(master) # This node first, so the others are found by their new addresses
	print(msg)
	script = str(repo_dir() / "python" / "hostsync.py") # Same path on every node (shared folder)
	entries, _ = phst.read_master(master)
	nodes = list(dict.fromkeys(names[0] for _, names, _ in entries if names[0] != pvar.hstname)) # Each node once
	failed = []
	for node in nodes:
		cmd = ["sudo", "-u", pvar.usrname, "ssh", "-o", "BatchMode=yes", "-o", "ConnectTimeout=5",
			"-o", "StrictHostKeyChecking=accept-new", node, "sudo", "-n", "python3", script, master]
		try:
			r = subprocess.run(cmd, capture_output=True, text=True, timeout=30)
		except subprocess.TimeoutExpired:
			r = None
		if r is not None and r.returncode == 0:
			print(r.stdout.rstrip())
			continue
		if r is None:
			why = "timed out"
		elif r.returncode == 255:
			why = "not reachable over SSH (off, or no SSH key - Network > SSH - Copy user key to host)"
		else:
			why = ((r.stdout + r.stderr).strip().splitlines() or ["failed"])[-1]
		print(f"{node}: NOT updated - {why}")
		failed.append(node)
	print(f"Done: {len(nodes) + 1 - len(failed)} of {len(nodes) + 1} node(s) updated" +
		(f", not updated: {', '.join(failed)} - run Hosts - Update this node there later" if failed else ""))
	input("Press enter to continue")
