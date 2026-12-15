# Python generic functions

import os
import subprocess
import python.variables as pvar
from python.utils import repo_dir
import python.hardware as phdw
import python.network as pnet
import python.security as psec
import python.envmod as pmod
import python.sdmimager as psdm
import python.zfs as pzfs
import python.cluster as pclu

def read_config():
	conf = "/boot/firmware/custom.conf"
	if os.path.exists(conf):
		with open(conf) as f:
			for line in f:
				line = line.strip()
				if not line or line.startswith("#") or "=" not in line:
					continue
				key, val = line.split("=", 1)
				pvar.arrconf[key.strip()] = val.strip()

def show_config(): # TODO
	data = pvar.arrconf
	for value in data:
		print(value)
	print()
	print(pvar.arrconf['gitrepo']) # Works

def set_owner(path, user):
	id = pvar.usrid
	for root, dirs, files in os.walk(path):
		# set perms on sub-directories  
		for momo in dirs:
			os.chown(os.path.join(root, momo), id, id)
		# set perms on files
		for momo in files:
			os.chown(os.path.join(root, momo), id, id)

def update_setup():
	gitdir = str(repo_dir())
	strurl = "https://github.com/" +  pvar.arrconf["gituser"] + "/" +  pvar.arrconf["gitrepo"] + ".git".strip()
	giturl = "".join(strurl.splitlines())
	cmd = "git pull " + giturl
	os.chdir(gitdir)
	os.system("git stash")
	os.system(cmd)
	set_owner(gitdir, pvar.usrid)
	input("Setup update done, press enter to continue")

def update_system():
	os.system("apt-get -y update")
	os.system("apt-get -y full-upgrade")
	os.system("rpi-eeprom-update")
	input("System update done, press enter to continue")

def show_system_summary():
	os.system("clear")
	print("\u0332".join("System Summary" + " (" + pvar.hstname + " - " + pvar.usrname + ")"))
	os.system("rpi-eeprom-update")
	os.system("free -mt")
	os.system("nmcli dev status")
	os.system("ufw status")
	show_config()
	input("Press enter to continue")

def setup_opencv():
	os.chdir(pvar.usrpath)
	# TODO - Check for previous installation
	strdep = "libjpeg-dev libpng-dev libavcodec-dev libavformat-dev libswscale-dev libgtk2.0-dev libcanberra-gtk* libgtk-3-dev libgstreamer1.0-dev gstreamer1.0-gtk3 libgstreamer-plugins-base1.0-dev gstreamer1.0-gl libxvidcore-dev libx264-dev python3-numpy python3-pip libtbbmalloc2 libdc1394-dev libv4l-dev v4l-utils libopenblas-dev libblas-dev liblapack-dev gfortran libhdf5-dev libprotobuf-dev libgoogle-glog-dev libgflags-dev protobuf-compiler"
	usropt = input("Install Server or Client (s/c): ").lower()
	if usropt == "s": # Server install
		if check_file("/etc/exports", "/usr/local") == "NOTEXT": # Server installed, add export
			with open("/etc/exports","a") as f:
				f.write("/usr/local " + pvar.arrconf["subnet"] + "(rw,sync,no_subtree_check,no_root_squash)\n")
			os.system("exportfs -ra")
		os.system("apt-get -y install " + strdep)
		os.system("git clone https://github.com/opencv/opencv.git")
		os.system("git clone https://github.com/opencv/opencv_contrib.git")
		os.mkdir("opencv/build")
		os.chdir("opencv/build")
		os.system("cmake -D CMAKE_BUILD_TYPE=RELEASE -D CMAKE_INSTALL_PREFIX=/usr/local -D OPENCV_EXTRA_MODULES_PATH=" + pvar.usrpath + "/opencv_contrib/modules -D ENABLE_NEON=ON -D WITH_OPENMP=ON -D WITH_OPENCL=OFF -D BUILD_TIFF=ON -D WITH_FFMPEG=ON -D WITH_TBB=ON -D BUILD_TBB=ON -D WITH_GSTREAMER=ON -D BUILD_TESTS=OFF -D WITH_EIGEN=OFF -D WITH_V4L=ON -D WITH_LIBV4L=ON -D WITH_VTK=OFF -D WITH_QT=OFF -D WITH_PROTOBUF=ON -D OPENCV_ENABLE_NONFREE=ON -D INSTALL_C_EXAMPLES=OFF -D INSTALL_PYTHON_EXAMPLES=OFF -D PYTHON3_PACKAGES_PATH=/usr/local/lib/python3.13/dist-packages -D OPENCV_GENERATE_PKGCONFIG=ON -D BUILD_EXAMPLES=OFF ..")
		os.system("make -j4 all")
		os.system("make install")
		os.system("ldconfig")
		os.chdir(pvar.usrpath)
		os.system("rm -rf opencv*")
		input("OpenCV server install done - press enter to continue")
	elif usropt == "c": # Client install
		if check_file("/etc/fstab", "/usr/local") == "NOTEXT":
			with open("/etc/fstab","a+") as f:
				f.write("pinode-1:/usr/local /usr/local    nfs4 rw,relatime,rsize=32768,wsize=32768,namlen=255,hard,proto=tcp,timeo=600,retrans=2,sec=sys,local_lock=none 0 0\n")
		# OpenCV in the shared /usr/local was built against these libraries, so every client needs them too
		os.system("apt-get -y install " + strdep)
		os.system("ldconfig")
		res = subprocess.run(["python3", "-c", "import cv2; print(cv2.__version__)"], capture_output=True, text=True)
		if res.returncode == 0:
			input(f"OpenCV client install done - cv2 {res.stdout.strip()} loads, press enter to continue")
		else:
			err = (res.stderr.strip().splitlines() or ["unknown error"])[-1]
			input(f"OpenCV client install done, but cv2 does not load - {err}. Is /usr/local mounted from pinode-1? Press enter to continue")
	else:
		input("Invalid entry - press enter to continue")	

def check_file(file, str):
	try:
		with open (file, 'r') as f:
			if str in f.read():
				res = "TEXT"
			else:
				res = "NOTEXT"                
	except:
		res = "NOFILE"
	return res
	#input(f"Result: {res} press enter to continue")

def show_menu(menu):
	prompt = "Select option: "
	while True:
		os.system("clear")
		for item in menu: # Show menu
			if menu.index(item) == 0: # Print underlined title + hostname
				print("\u0332".join(item.split("#")[0] + " (" + pvar.hstname + " - " + pvar.usrname + ")"))
			else:
				print(f"{menu.index(item)})\t {item.split("#")[0]}".expandtabs(2))
		try: # Process input
			value = input(prompt)
			ival = int(value)
			if 0 < ival < len(menu): # Action selected
				if ival == (len(menu) - 1): # Last menu item = Back/Quit
					break
				else:
					act = menu[ival].split("#")[1]
					exec(f"{act}")                           
			else:
				input("Invalid integer " + str(ival) + " , press enter to continue")
				continue
		except ValueError:
			if value.lower() == "b": # Back selected
				break
			elif value.lower() == "q": # Quit selected
				break
			else:
				input("Invalid input " + value + " , press enter to continue")
				continue

#def check_mount():
	

def test_func():
	read_config()
	print(pvar.usrname)
	print(pvar.usrid)
	print(pvar.usrpath)
	print(pvar.hstname)
	print(pvar.arrconf['gitrepo'])
	show_config()
	input("Continue")
