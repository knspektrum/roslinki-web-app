import os
import subprocess
import sys
from gpiozero import Button

SWITCH_PIN = 17
REPO = "/home/admin/roslinki-web-app"
PROD_BRANCH = "main"
DEV_BRANCH = "development"
ENTRYPOINT = "services/rpi_service.py"

switch = Button(SWITCH_PIN)
branch = DEV_BRANCH if switch.is_pressed else PROD_BRANCH
switch.close()

print(f"Switch -> launching '{branch}'")

# ---- Select branch and pull latest ----
subprocess.run(["git", "-C", REPO, "fetch", "origin", branch], check=False)
subprocess.run(["git", "-C", REPO, "checkout", branch], check=True)
subprocess.run(["git", "-C", REPO, "pull", "--ff-only", "origin", branch], check=False)

# ---- Launch on the selected branch ----
os.chdir(REPO)
os.execv(sys.executable, [sys.executable, ENTRYPOINT])