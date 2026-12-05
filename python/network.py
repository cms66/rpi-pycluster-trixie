# Network functions
# TODO - update NFS firewall rule

import os
import subprocess
import python.variables as pvar
import python.general as pgen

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
