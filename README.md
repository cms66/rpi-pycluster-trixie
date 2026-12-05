# rpi-pycluster-trixie
Python setup and management for a home RPi cluster (64-bit Debian Trixie).

## Assumptions
- One or more 64 bit Raspberry Pi available
- Router is configured with reserved IP addresses. My example uses
  - Nodes - LAN = 192.168.1.1 to 192.168.1.99
  - Nodes - WiFi = 192.168.1.100 to 192.168.1.199
  - Other devices = 192.168.1.200 to 192.168.1.253
  - Router = 192.168.1.254

## First setup (Server)
- Burn image (latest 64 bit Lite or Desktop version) using Raspberry Pi Imager or similar.
- Remount drive (if needed)
- Create files in visible partition
  - hosts.txt (add entries for nodes in your cluster, one per line)
```
192.168.1.1   pinode-1  pinode-1.local 
```
-  - custom.conf (add/modify following lines).
```
  wificountry=mycountry
  wifissid=myssid
  wifipassword=mywifipassword
  gituser=cms66
  gitrepo=rpi-pycluster-trixie
  gitlocaldir=/data/current/src/git
  defsysdir=/usr/local
  defdatadir=/data/current
  imgdirectory=/data/current/sdm/images
  cams=("imx708" "imx219" "ov5647")
  subnet=192.168.1.0/24
```

- Login as created user and run 

```
wget https://raw.githubusercontent.com/cms66/rpi-pycluster-trixie/main/setup.py; sudo python ./setup.py
```
A reboot is recommended, otherwise reload bash

```
source .bashrc
```

You can then use bash aliases
- mps (Setup menu)
- mvp (Activate python Virtual Environment)
- dvp (Deactivate python Virtual Environment)
- spr (Reboot)
- spo (Poweroff)

## Second setup (Server)
- Open setup menu
- Hardware
-  - If you have Raspberry Pi 5 or Compute Module 5, you can increase PCIe speed from Gen 2 (5 GT/s) to Gen 3 (8 GT/s)
- Network
-   - Create user SSH keys (exit and connect/login to check)
    - Install NFS Server
    - Add local exports
    -   - System (default is /usr/local)
        - Data (default is /data/current)
- Environment Modules
-   - Install Server
- SDM
-   - Install Server
- OpenCV
-   - Install Server
## Third setup (Client/Node)
- Open setup menu
- Hardware
-  - If you have Raspberry Pi 5 or Compute Module 5, you can increase PCIe speed from Gen 2 (5 GT/s) to Gen 3 (8 GT/s)
- Network
-   - Create user SSH keys (exit and connect/login to check)
    - Add remote mounts
    -   - System (default is /usr/local)
        - Data (default is /data/current)
- Environment Modules
-   - Install Client
- SDM
-   - Install Client
- OpenCV
-   - Install Client

## Uploading local changes
Update setup uploads changes made in the local copy of the repo before downloading.
GitHub needs a sign-in for uploads, even for a public repo. Update setup uses the normal
user's own git sign-in, set up once, for example:
  git config --global credential.helper store   (then the first push asks for username + token and saves them)
or an SSH key added to GitHub with the repo's remote set to git@github.com:<user>/<repo>.git.
Optionally, gitpat=<token> in custom.conf is used instead.
