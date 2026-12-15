import os
import subprocess
import sys
from gpiozero import Button

SWITCH_PIN = 17
REPO = "/home/admin/roslinki-web-app"
PROD_BRANCH = "main"
DEV_BRANCH = "development"
ENTRYPOINT = "app/main.py"

switch = Button(SWITCH_PIN)
branch = DEV_BRANCH if switch.is_pressed else PROD_BRANCH
switch.close()

print(f"Switch -> launching '{branch}'")

subprocess.run(["git", "-C", REPO, "fetch", "origin", "{DEV_BRANCH}"], check=False)
subprocess.run(["git", "-C", REPO, "checkout", branch, "--", "services/rpi_service.py"], check=True)
subprocess.run(["git", "-C", REPO, "pull", "--ff-only"], check=False)

#---- Launch main file----