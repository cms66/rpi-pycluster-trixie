# Python setup - firstrun
# Imports
import sys, os

# Setup variables
hstname = str(os.uname()[1])
usrname = os.getlogin() # Gives user with/without sudo
arrconf = {}

def read_config():
	conf = "/boot/firmware/custom.conf"
	if os.path.exists(conf):
		with open(conf) as f:
			for line in f:
				line = line.strip()
				if not line or line.startswith("#") or "=" not in line:
					continue
				key, val = line.split("=", 1)
				arrconf[key.strip()] = val.strip()

def set_default_shell():
	os.system("dpkg-divert --remove --no-rename /usr/share/man/man1/sh.1.gz")
	os.system("dpkg-divert --remove --no-rename /bin/sh")
	os.system("ln -sf bash.1.gz /usr/share/man/man1/sh.1.gz")
	os.system("ln -sf bash /bin/sh")
	os.system("dpkg-divert --add --local --no-rename /usr/share/man/man1/sh.1.gz")
	os.system("dpkg-divert --add --local --no-rename /bin/sh")
	input("Default shell set to Bash, press enter to continue")

def create_users():
	os.system("groupadd -r -g 983 munge")
	os.system("useradd -r -g munge -u 983 -d /var/lib/munge -s /sbin/nologin munge")
	os.system("groupadd -r -g 984 slurm")
	os.system("useradd -r -m -c 'SLURM workload manager' -d /var/lib/slurm -u 984 -g slurm -s /bin/bash slurm")
	input("Create users done, press enter to continue")

def update_system():
	os.system("apt-get -y update")
	os.system("apt-get -y full-upgrade")
	os.system("apt-get -y install python3-dev gcc g++ libdtovl0 libomp-dev git build-essential cmake pkg-config make nfs-common screen htop stress-ng zip bzip2 fail2ban ufw ntpsec-ntpdate pkgconf openssl python3-setuptools libgpiod-dev mmc-utils smartmontools munge cgroup-tools libcgroup-dev autoconf libtool curl libcurl4-openssl-dev systemd-dev swig")
	os.system("rpi-eeprom-update")
	input("System update done, press enter to continue")

def setup_slurm_dirs():
	os.makedirs("/var/spool/slurm", exist_ok=True)
	os.makedirs("/var/log/slurm", exist_ok=True)
	os.system("chown -R slurm:slurm /var/spool/slurm")
	os.system("chown -R slurm:slurm /var/log/slurm")
	input("Slurm directories created, press enter to continue")

def setup_nfs_client():
	os.system("sed -i 's/NEED_STATD=/NEED_STATD=no/g' /etc/default/nfs-common")
	os.system("sed -i 's/NEED_IDMAPD=/NEED_IDMAPD=yes/g' /etc/default/nfs-common")
	input("NFS client settings updated, press enter to continue")

def setup_firewall():
	usropt = input("Allow remote ssh acces (y/n): ").lower()
	if usropt == "y":
		os.system("ufw allow 22/tcp")
	else:
		os.system("ufw allow from " + arrconf['subnet'].strip() + " to any port 22 proto tcp")
	os.system("ufw logging on")
	os.system("ufw --force enable")
	input("Firewall setup done, press enter to continue")

def setup_git():
	strdir = arrconf["gitlocaldir"] + "/" +  arrconf["gitrepo"].strip()
	gitdir = "".join(strdir.splitlines())
	os.makedirs(gitdir, exist_ok=True)
	strurl = "https://github.com/" +  arrconf["gituser"] + "/" +  arrconf["gitrepo"] + ".git".strip()
	giturl = "".join(strurl.splitlines())
	cmd = "git clone " + giturl + " " + gitdir
	os.system(cmd)
	os.system(f"chown -R {usrname}:{usrname} {gitdir}") # git refuses repos owned by another user
	input("Git setup done, press enter to continue")

def update_bashrc():
	strfile = "/home/" + usrname + "/.bashrc"
	strdir = arrconf["gitlocaldir"] + "/" +  arrconf["gitrepo"].strip()
	gitdir = "".join(strdir.splitlines())
	with open(strfile, "a") as f:
		f.write("alias spo='sudo poweroff'\n")
		f.write("alias spr='sudo reboot'\n")
		f.write("alias lsb='sudo udevadm trigger; lsblk'\n")
		f.write("alias mps='sudo python " + gitdir + "/main.py'\n")
	input("bashrc update done, press enter to continue")

def update_hosts():
	with open("/etc/hosts", "w") as fout:
		fout.write("127.0.0.1	localhost\n")
		fout.write("127.0.1.1	" + hstname + "\n")
		fout.write("# Local nodes\n")
		with open("/boot/firmware/hosts.txt", "r") as fin:
			for line in fin:
				fout.write(line)                
	input("hosts update done, press enter to continue")

def create_venv():
	os.system("python -m venv --system-site-packages /home/" + usrname + "/.venv")
	# Create Bash shortcuts to activate/deactivate Virtual Envirnment
	with open("/home/" + usrname + "/.bashrc", "a") as fout:
		fout.write("alias mvp='source ~/.venv/bin/activate'\n")
		fout.write("alias dvp='deactivate'\n")
	os.system("chown -R " + usrname + ":" + usrname + " /home/" + usrname + "/.venv")
	input("Python Virtual Environment created, press enter to continue")

def setup_fail2ban():
	os.system("cp /etc/fail2ban/fail2ban.conf /etc/fail2ban/fail2ban.local")
	os.system("cp /etc/fail2ban/jail.conf /etc/fail2ban/jail.local")
	# TODO - local config
	input("Fail2ban setup done, press enter to continue")	

def main():
	read_config()
	set_default_shell()
	create_users()
	setup_slurm_dirs()
	update_system()
	# Modify new + existing installs
	# cgroup v2 only (needed by Slurm). Pi firmware disables the memory controller, cgroup_enable=memory turns it back on
	os.system("sed -i 's/rootwait/rootwait cgroup_enable=cpuset cgroup_enable=memory cgroup_memory=1 systemd.unified_cgroup_hierarchy=1 systemd.legacy_systemd_cgroup_controller=0 cgroup_no_v1=all ipv6.disable=1/g' /boot/firmware/cmdline.txt")
	os.system("sed -i 's/#PermitRootLogin prohibit-password/PermitRootLogin no/g' /etc/ssh/sshd_config")
	os.system("sed -i 's/#PubkeyAuthentication yes/PubkeyAuthentication yes/g' /etc/ssh/sshd_config")
	os.system("sed -i 's/#FallbackNTP/FallbackNTP/g' /etc/systemd/timesyncd.conf")
	os.system("sed -i 's/default/latest/g' /etc/default/rpi-eeprom-update")
	os.system("touch /etc/cloud/cloud-init.disabled")
	os.system("loginctl enable-linger")
	setup_nfs_client()
	setup_git()
	update_bashrc()
	setup_firewall()
	update_hosts()
	create_venv()
	setup_fail2ban() # TODO
	os.system("chown -R " + usrname + ":" + usrname + " /data/*")
	input("Setup done, press enter to continue (reboot recommended)")
	os.remove(__file__)

if __name__ == "__main__":
	main()
