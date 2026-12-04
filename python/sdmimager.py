# SDM functions
# Imports
import os
import json
import lzma
import shutil
import urllib.request
from pathlib import Path
import python.variables as pvar

CATEGORIES_URL = "https://downloads.raspberrypi.org/operating-systems-categories.json"

def install_sdm_server():
	os.system("apt-get -y install rpiboot") # For Compute module eMMC drives
	os.system("curl -L https://raw.githubusercontent.com/gitbls/sdm/master/install-sdm | bash")
	os.makedirs("/data/current/sdm/images/archive", exist_ok=True)
	os.makedirs("/data/current/sdm/images/current", exist_ok=True)
	os.makedirs("/data/current/sdm/images/latest", exist_ok=True)
	input("SDM server install done, press enter to continue")
	
def install_sdm_client():
	input("install client - TODO, press enter to continue")

def update_latest_images():
	input("update latest images - TODO, press enter to continue")

def _first_release_date(node):
    """Return the first "releaseDate" value in document order (matches grep | head -n 1)."""
    if isinstance(node, dict):
        for key, value in node.items():
            if key == "releaseDate" and isinstance(value, str):
                return value
            found = _first_release_date(value)
            if found:
                return found
    elif isinstance(node, list):
        for item in node:
            found = _first_release_date(item)
            if found:
                return found
    return None


def get_latest_version():
    with urllib.request.urlopen(CATEGORIES_URL) as resp:
        data = json.load(resp)
    version = _first_release_date(data)
    if not version:
        raise RuntimeError("Could not find releaseDate in " + CATEGORIES_URL)
    return version


def download(url, dest_dir):
    """Download url into dest_dir (like wget -P) and return the saved path."""
    dest = dest_dir / url.rsplit("/", 1)[-1]
    print(f"Downloading {url}")
    with urllib.request.urlopen(url) as resp, open(dest, "wb") as out:
        shutil.copyfileobj(resp, out, length=1024 * 1024)
    return dest


def extract_xz(xz_path):
    """Decompress file.img.xz to file.img and remove the .xz (like unxz)."""
    img_path = xz_path.with_suffix("")
    with lzma.open(xz_path, "rb") as src, open(img_path, "wb") as dst:
        shutil.copyfileobj(src, dst, length=1024 * 1024)
    xz_path.unlink()
    return img_path


def download_latest_os_images(imgdir, usrname):
    latest_dir = Path(pvar.imgdir) / "latest"

    # Latest images - TODO - check releaseDate is in url
    verlatest = get_latest_version()
    verdownload = verlatest
    url64lite = (
        "https://downloads.raspberrypi.org/raspios_lite_arm64/images/"
        f"raspios_lite_arm64-{verlatest}/{verdownload}-raspios-trixie-arm64-lite.img.xz"
    )
    url64desk = (
        "https://downloads.raspberrypi.org/raspios_arm64/images/"
        f"raspios_arm64-{verlatest}/{verdownload}-raspios-trixie-arm64.img.xz"
    )

    # Replace uncustomized latest images
    # TODO - check if new versions available
    latest_dir.mkdir(parents=True, exist_ok=True)
    for old in latest_dir.glob("*.img"):
        if old.is_dir():
            shutil.rmtree(old)
        else:
            old.unlink()
    input(f"Dir = {latest_dir}/")

    # Download latest images and extract
    print("Downloading latest images")
    downloaded = [download(url, latest_dir) for url in (url64lite, url64desk)]
    print("Downloads done, extracting images")
    for xz in downloaded:
        img = extract_xz(xz)
        shutil.chown(img, user=usrname, group=usrname)

    input(f"Downloads for {verlatest} to {latest_dir} complete, press enter to continue")

def create_image():
	input("create image - TODO, press enter to continue")

def modify_image():
	input("modify image - TODO, press enter to continue")

def burn_image():
	input("burn image - TODO, press enter to continue")
