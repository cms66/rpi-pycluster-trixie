# Network functions
# TODO - update NFS firewall rule

import os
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
		os.system(f"echo '{nfsdir} {snet}(rw,sync,no_subtree_check,no_root_squash)' >> /etc/exports")
		os.system("systemctl daemon-reload")
		input("Export created - press enter to continue")
	elif exp == "TEXT":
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
		os.system(f"echo '{remnode}:{nfsdir} {nfsdir}    nfs4 rw,relatime,rsize=32768,wsize=32768,namlen=255,hard,proto=tcp,timeo=600,retrans=2,sec=sys,local_lock=none 0 0' >> /etc/fstab")
		os.system("systemctl daemon-reload")
		input("Mount created - press enter to continue")
	elif mnt == "TEXT":
		input("Mount exists - press enter to continue")
	elif mnt == "NOFILE":
		input("File not found - press enter to continue")
	input("NFS remote mount done - press enter to continue")
