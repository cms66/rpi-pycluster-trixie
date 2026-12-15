# Python variables
import os
from pwd import getpwnam
	
hstname = str(os.uname()[1])
usrname = os.getlogin() # Gives user with/without sudo
usrid = getpwnam(usrname).pw_uid
usrpath = f"/home/{usrname}"
arrconf = {}
defimgdir = "/data/current/sdm/images" # Override with imgdirectory= in custom.conf

# Menus
mnuMainFull = [
"Setup - Main menu#",
"System summary#show_system_summary()",
"Update setup#update_setup()",
"Update system#update_system()",
"Hardware#show_menu(pvar.mnuHardwareFull)",
"Network#show_menu(pvar.mnuNetworkFull)",
"Environment Modules#show_menu(pvar.mnuModulesFull)",
"Cluster (Munge/Slurm/OpenMPI)#show_menu(pvar.mnuClusterFull)",
"OpenCV#setup_opencv()",
"SDM#show_menu(pvar.mnuSDMFull)",
"ZFS#show_menu(pvar.mnuZFSFull)",
"Test#test_func()",
"Back|Quit#"]

mnuClusterFull=[
"Setup - Cluster menu#",
"Munge - Server#pclu.setup_munge_server()",
"Munge - Client#pclu.setup_munge_client()",
"Install - Cluster dependencies#pclu.install_cluster_deps()",
"Install - Server plugins#pclu.install_server_plugins()",
"Install - Slurm - Server#pclu.install_slurm_server()",
"Install - Slurm - Client#pclu.install_slurm_client()",
"Update Slurm config#pclu.update_slurm_config()",
"Slurm - Add node#pclu.add_slurm_node()",
"Slurm - Remove node#pclu.remove_slurm_node()",
"Slurm - List nodes#pclu.list_slurm_nodes()",
"Slurm - Test nodes#pclu.test_cluster()",
"Slurm - Performance test (Monte Carlo Pi)#pclu.test_performance()",
"Install - OpenMPI - Server#pclu.install_openmpi_server()",
"Install - MPI4py - Server#pclu.install_mpi4py_server()",
"Back|Quit#"]

mnuHardwareFull=[
"Setup - Hardware menu#",
"PCIe - Enable Gen 3#phdw.setup_pcie()",
"PCIe - Set Gen 2 (default)#phdw.set_pcie_gen2()",
"Hailo-8 - Install#phdw.setup_hailo()",
"Hailo-8 - Test#phdw.test_hailo()",
"Hailo-8 - Camera demo#phdw.hailo_camera_demo()",
"Camera - CSI#phdw.setup_cam_csi()",
"Camera - Web stream#phdw.camera_web_stream()",
"I2C#phdw.setup_i2c()",
"I2C - Test sensors#phdw.test_i2c_sensors()",
"Steppers - Test#phdw.test_steppers()",
"Drive - Test moves#phdw.test_drive()",
"Ultrasonic - Test (HC-SR04)#phdw.test_ultrasonic()",
"GPS - PA1010D#phdw.setup_gps_pa1010d()",
"Python - USB (pyusb)#phdw.setup_python_usb()",
"Back|Quit#"]

mnuNetworkFull=[
"Setup - Network menu#",
"SSH - Create user keys#pnet.create_user_ssh_keys()",
"SSH - Copy user key to host#pnet.copy_user_ssh_keys()",
"SSH - Remove host from known hosts#pnet.delete_node_from_known_hosts()",
"Hosts - Edit master hosts.txt#pnet.edit_master_hosts()",
"Hosts - Update this node#pnet.update_hosts_node()",
"Hosts - Update all nodes#pnet.update_hosts_all()",
"NFS - Install Server#pnet.install_nfs_server()",
"NFS - Add local export#pnet.add_nfs_export()",
"NFS - Add remote mount#pnet.add_nfs_remote()",
"Back|Quit#"]

mnuSecurityFull=[
"Setup - Security menu#",
"UFW - Status#psec.get_ufw_status()",
"Back|Quit#"]

mnuModulesFull=[
"Setup - Modules menu#",
"Install - Server#pmod.install_modules_server()",
"Install - Client#pmod.install_modules_client()",
"Back|Quit#"]

mnuSDMFull=[
"Setup - SDM menu#",
"Install - Server#psdm.install_sdm_server()",
"Install - Client#psdm.install_sdm_client()",
"Update latest images#psdm.download_latest_os_images()",
"Modify image#psdm.modify_image()",
"Burn image#psdm.burn_image()",
"Back|Quit#"]

mnuZFSFull=[
"Setup - ZFS menu#",
"Install ZFS#pzfs.install_zfs_local()",
"Create pool#pzfs.create_zfs_pool()",
"Import pool#pzfs.import_zfs_pool()",
"Set pool mount point#pzfs.set_zfs_pool_mount()",
"Create dataset#pzfs.create_zfs_dataset()",
"Pool status#pzfs.check_zpool_status()",
"Destroy pool#pzfs.destroy_zfs_pool()",
"Back|Quit#"]
