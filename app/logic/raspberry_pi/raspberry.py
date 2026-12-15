from pathlib import Path
from datetime import datetime

import os
import requests
import logging as log

from app.frontend.utils import get_logger


class RaspberryController:
    logger: log.Logger

    def __init__(
        self,
        url: str = "127.0.0.1",
        port: int = 5003,
        img_dir: str = "Photos",
    ):
        self._url = url
        self.port = port
        self.logger = get_logger(f"RPI-{url}")
        self.img_dir = Path(img_dir)
        os.makedirs(img_dir, exist_ok=True)

    @property
    def url(self) -> str:
        return f"{self._url}:{self.port}"

    @url.setter
    def url(self, address: str):
        self._url, self.port = address.split(":")

    def capture_photo(self, filename: str | None = None) -> Path | None:
        try:
            r = requests.post(f"http://{self.url}/capture", timeout=30)
        except Exception as e:
            self.logger.error(f"Sygnał nie dotarł do Malinki! Przyczyna: {e}")
            return None
        if r.status_code != 200:
            self.logger.error("Unexpected error")
            return None

        if filename is None:
            filename = f"photo_{datetime.now().strftime('%Y%m%d_%H%M%S')}.jpg"

        path = self.img_dir / filename
        with open(path, "wb") as f:
            f.write(r.content)
        return path

    def health_check(self) -> bool:
        try:
            r = requests.get(f"http://{self.url}/health", timeout=5)
            return r.status_code == 200
        except Exception:
            return False
    
    def check_version(self) -> dict | None:
        try:
            res = requests.get(f"http://{self.url}/health", timeout=5)
            if res.status_code == 200:
                return res.json()
            
        except Exception:
            pass
        return None

    def check_magenta_pin_status(self) -> bool | None:
        try:
            res = requests.get(f"http://{self.url}/magenta_pin", timeout=5)
            if res.status_code == 200:
                return res.json().get("pin_status")
            
        except Exception:
            pass
        return None

    def send_arduino_command(self, cmd: str) -> bool:
        base_url = self.url if self.url.startswith("http") else f"http://{self.url}"
        try:
            res = requests.post(
                f"{base_url}/arduino",
                json={"cmd": cmd},
                timeout=5,
            )
            if res.status_code == 200 and res.json().get("status") == "ok":
                self.logger.info(f"Wysłano komendę '{cmd}' do RPi")
                return True
            self.logger.error(f"Błąd komendy '{cmd}' na RPi: {res.text}")
        except Exception as e:
            self.logger.error(f"Nie udało się wysłać komendy '{cmd}' do RPi: {e}")
        return False

    def set_magenta_light(self, turn_on: bool) -> bool:
        """Włącza ('L') lub wyłącza ('D') światło magenta."""
        return self.send_arduino_command("L" if turn_on else "D")

    def set_white_light(self, turn_on: bool) -> bool:
        """Włącza ('C') lub wyłącza ('X') białe światło (LED-y kamery)."""
        return self.send_arduino_command("C" if turn_on else "X")

    def reboot(self) -> bool:
        """Wysyła żądanie restartu systemu (sudo reboot) do Maliny."""
        base_url = self.url if self.url.startswith("http") else f"http://{self.url}"
        try:
            res = requests.post(f"{base_url}/reboot", timeout=5)
            if res.status_code == 200 and res.json().get("status") == "ok":
                self.logger.info("Wysłano polecenie REBOOT do Maliny")
                return True
            self.logger.error(f"Błąd rebootu Maliny: {res.text}")
        except Exception as e:
            self.logger.error(f"Nie udało się wysłać polecenia reboot do RPi: {e}")
        return False

#---- Do testowania ----
if __name__ == "__main__":
    log.basicConfig(level=log.DEBUG)
    rpi_c = RaspberryController("127.0.0.1", 5003)
    print("Bumped" if rpi_c.health_check() else "Bump failed :(")
