import time
from typing import Any
from dataclasses import dataclass

import threading
import requests
from datetime import datetime, timedelta, timezone

from app.frontend.utils import get_logger
from app.database.connection import SESSION
from app.database.models import ChamberParameters, Measurements
from app.logic.raspberry_pi.raspberry import RaspberryController


@dataclass
class Field:
    name: str
    fullname: str
    value: Any
    min_value: int | None = None
    max_value: int | None = None 


class ChamberConfig:
    def __init__(
        self,
        name: str,
        light_start_hour: int = 8,
        light_start_minute: int = 0,
        light_duration_hours: int = 12,
        light_duration_minutes: int = 0,
        pump_start_hour: int = 9,
        pump_duration_seconds: int = 5,
        sensor_delay: int = 60,
        camera_frequency: int = 3600,
    ):
        self.lock = threading.RLock()
        self.name = name
        
        self.light_start_hour = light_start_hour
        self.light_start_minute = light_start_minute
        self.light_duration_hours = light_duration_hours
        self.light_duration_minutes = light_duration_minutes
        self.pump_start_hour = pump_start_hour
        self.pump_duration_seconds = pump_duration_seconds
        
        self.sensor_delay = sensor_delay
        self.camera_frequency = camera_frequency

        self.raspberry = RaspberryController(img_dir=f"{name}-images")

        # Runtime status variables (accessible in Streamlit)
        self.is_light_on: bool = False
        self.is_camera_light_on: bool = False
        self.last_temperature: float | None = None
        self.last_humidity: float | None = None
        self.last_light_intensity: float | None = None
        self.last_sensor_reading_time: datetime | None = None

        self.last_magenta_pin_status: bool = True

        self.manual_magenta_override: bool | None = None
        self.white_light_turned_on_at: datetime | None = None
        self._was_magenta_on_before_white: bool = False


    def reader(self) -> list[Field]:
        return [
            Field("light_start_hour", "Godzina włączenia (0-23)", self.light_start_hour, min_value=0, max_value=23),
            Field("light_start_minute", "Minuta włączenia (0-59)", self.light_start_minute, min_value=0, max_value=59),
            Field("light_duration_hours", "Czas świecenia (godziny)", self.light_duration_hours, min_value=0, max_value=24),
            Field("light_duration_minutes", "Czas świecenia (minuty)", self.light_duration_minutes, min_value=0, max_value=59),
            Field("pump_start_hour", "Godzina włączenia pompy (0-23)", self.pump_start_hour, min_value=0, max_value=23),
            Field("pump_duration_seconds", "Czas pompowania (w sekundach)", self.pump_duration_seconds, min_value=1),
            Field("sensor_delay", "Opóźnienie czujników (w sekundach)", self.sensor_delay, min_value=10),
            Field("camera_frequency", "Częstotliwość zdjęć (w sekundach)", self.camera_frequency, min_value=10),
        ]


    def set(
        self,
        light_start_hour: int | None = None,
        light_start_minute: int | None = None,
        light_duration_hours: int | None = None,
        light_duration_minutes: int | None = None,
        pump_start_hour: int | None = None,
        pump_duration_seconds: int | None = None,
        sensor_delay: int | None = None,
        camera_frequency: int | None = None,
        rpi_address: str | None = None,

    ) -> None:
        
        if light_start_hour is not None: self.light_start_hour = light_start_hour
        if light_start_minute is not None: self.light_start_minute = light_start_minute
        if light_duration_hours is not None: self.light_duration_hours = light_duration_hours
        if light_duration_minutes is not None: self.light_duration_minutes = light_duration_minutes
        if pump_start_hour is not None: self.pump_start_hour = pump_start_hour
        if pump_duration_seconds is not None: self.pump_duration_seconds = pump_duration_seconds
        if sensor_delay is not None: self.sensor_delay = sensor_delay
        if camera_frequency is not None: self.camera_frequency = camera_frequency
        if rpi_address is not None: self.raspberry.url = rpi_address

    @classmethod
    def load(cls, name: str) -> "ChamberConfig":
        logger = get_logger(f"Config-{name}")
        with SESSION() as session:
            config: ChamberParameters | None = (
                session.query(ChamberParameters)
                .where(ChamberParameters.chamber_name == name)
                .order_by(ChamberParameters.date.desc())
                .first()
            )
        logger.debug(repr(config))
        if config is None:
            chamber_config = ChamberConfig(name)
            config = chamber_config.to_config_params()
            logger.debug("Config not found, submitting a new one")
            with SESSION() as session:
                session.add(config)
                session.commit()
            return cls.load(name)
        return cls.from_config_params(config)

    def save(self):
        logger = get_logger(f"Config-{self.name}")
        config = self.to_config_params()
        logger.debug(f"Saving configs\n{repr(config)}")
        with SESSION() as session:
            session.add(config)
            session.commit()
        self.manual_magenta_override = None

    def toggle_magenta_light(self, current_magenta_state: bool | None = None) -> bool:
        """Ręczne włączenie/wyłączenie światła magenta z Dashboardu."""
        with self.lock:
            currently_on = self.is_light_on if current_magenta_state is None else current_magenta_state
            target_state = not currently_on
            white_was_on = self.is_camera_light_on

        if white_was_on:
            self.raspberry.set_white_light(False)

        ok = self.raspberry.set_magenta_light(target_state)
        if ok:
            with self.lock:
                if white_was_on:
                    self.is_camera_light_on = False
                    self.white_light_turned_on_at = None
                self.is_light_on = target_state
                self.last_magenta_pin_status = not target_state
                self.manual_magenta_override = target_state
        return ok

    def toggle_white_light(self, current_magenta_state: bool | None = None) -> bool:
        """Ręczne włączenie/wyłączenie białego światła z Dashboardu."""
        with self.lock:
            target_state = not self.is_camera_light_on
            magenta_now = self.is_light_on if current_magenta_state is None else current_magenta_state

        ok = self.raspberry.set_white_light(target_state)
        if ok:
            with self.lock:
                self.is_camera_light_on = target_state
                if target_state:
                    self.white_light_turned_on_at = datetime.now()
                    self._was_magenta_on_before_white = magenta_now
                    self.is_light_on = False
                    self.last_magenta_pin_status = True
                else:
                    self.white_light_turned_on_at = None
                    self.is_light_on = self._was_magenta_on_before_white
                    self.last_magenta_pin_status = not self._was_magenta_on_before_white
        return ok
    def reboot_chamber(self) -> bool:
        """Restartuje Malinę przypisaną do komory i resetuje chwilowe flagi stanu."""
        ok = self.raspberry.reboot()
        if ok:
            with self.lock:
                self.is_light_on = False
                self.is_camera_light_on = False
                self.white_light_turned_on_at = None
                self.last_magenta_pin_status = True
                self.manual_magenta_override = None
        return ok

    @classmethod
    def from_config_params(cls, parameters: ChamberParameters) -> "ChamberConfig":
        
        config = cls(
            name=parameters.chamber_name,
            light_start_hour=parameters.light_start_hour,
            light_start_minute=parameters.light_start_minute,
            light_duration_hours=parameters.light_duration_hours,
            light_duration_minutes=parameters.light_duration_minutes,
            pump_start_hour=parameters.pump_start_hour,
            pump_duration_seconds=parameters.pump_duration_seconds,
            sensor_delay=parameters.sensor_delay,
            camera_frequency=parameters.camera_frequency,
        )
        
        if getattr(parameters, "rpi_address", None):
            config.raspberry.url = parameters.rpi_address
            
        return config

    def to_config_params(self) -> ChamberParameters:
        return ChamberParameters(
            chamber_name=self.name,
            date=datetime.now(timezone.utc),
            light_start_hour=self.light_start_hour,
            light_start_minute=self.light_start_minute,
            light_duration_hours=self.light_duration_hours,
            light_duration_minutes=self.light_duration_minutes,
            pump_start_hour=self.pump_start_hour,
            pump_duration_seconds=self.pump_duration_seconds,
            sensor_delay=self.sensor_delay,
            camera_frequency=self.camera_frequency,
            rpi_address = self.raspberry.url
        )
    
    def __enter__(self):
        self.lock.acquire()
        return self
    
    def __exit__(self, exc_type, exc_value, traceback):
        self.lock.release()

class Chamber:
    def __init__(self, config: ChamberConfig):
        self.config: ChamberConfig = config
        self.logger = get_logger(self.config.name)

        self.is_light_on = False
        self.last_pump_date = None
        
        # TUTAJ MUSI BYĆ SAMO datetime.now()
        self.sensor_next_run = datetime.now()
        self.camera_next_run = datetime.now()

    def _send_to_rpi(self, cmd: str) -> dict | None:
        url = self.config.raspberry.url
        if not url.startswith("http"):
            url = f"http://{url}"
            
        try:
            # Zmienione: Teraz zwracamy odpowiedź w formacie JSON z Malinki
            res = requests.post(f"{url}/arduino", json={"cmd": cmd}, timeout=5)
            self.logger.info(f"Wysłano komendę '{cmd}' do RPi")
            return res.json()
        except requests.exceptions.RequestException as e:
            self.logger.error(f"Błąd wysyłania komendy '{cmd}' do RPi: {e}")
            return None

    def is_within_light_schedule(self, current_time: datetime) -> bool:
        """Sprawdza, czy obecna godzina mieści się w zdefiniowanym harmonogramie świecenia."""
        with self.config:
            start_h = self.config.light_start_hour
            start_m = self.config.light_start_minute
            duration_h = self.config.light_duration_hours
            duration_m = self.config.light_duration_minutes

        start_mins = start_h * 60 + start_m
        duration_mins = duration_h * 60 + duration_m
        current_mins = current_time.hour * 60 + current_time.minute
        end_mins = (start_mins + duration_mins) % (24 * 60)

        if start_mins <= end_mins:
            return start_mins <= current_mins < end_mins
        return current_mins >= start_mins or current_mins < end_mins

    def manage_light_by_lux(self, current_time: datetime, max_lux_threshold: float = 500.0) -> None:
# Steruje światłem magenta (doświetlaniem roślin) na podstawie harmonogramu i natężenia światła:
#Włącza światło tylko wtedy, gdy trwa dzień wg harmonogramu ORAZ natężenie światła jest poniżej progu (500 lx).
    #Wyłącza światło, gdy minął czas świecenia wg harmonogramu LUB natężenie światła wynosi >= 500 lx.
        with self.config:
            if self.config.is_camera_light_on:
                # W Arduino komenda 'C' sama gasi białe LED-y po 60 sekundach (Zegar 2)
                if (
                    self.config.white_light_turned_on_at is not None
                    and (datetime.now() - self.config.white_light_turned_on_at).total_seconds() >= 60
                ):
                    self.config.is_camera_light_on = False
                    self.config.white_light_turned_on_at = None
                    self.config.is_light_on = self.config._was_magenta_on_before_white
                    self.is_light_on = self.config.is_light_on
                else:
                    return  # Nie przełączamy magenty automatycznie, gdy świeci białe światło
            manual_override = self.config.manual_magenta_override

        schedule_active = self.is_within_light_schedule(current_time)
        current_lux = self.config.last_light_intensity if self.config.last_light_intensity is not None else 0
        lux_status = False if (current_lux - max_lux_threshold) <= 0 else True

        should_be_on = schedule_active

        url = self.config.raspberry.url
        if not url.startswith("http"):
            url = f"http://{url}"
        magenta_status: bool | None = None
        try:
            res = requests.get(f"{url}/magenta_pin", timeout=5)
            if res.status_code == 200:
                magenta_status = res.json().get("pin_status")
                self.logger.debug(f"Wysłało M {magenta_status}")
            else:
                self.logger.debug(f"NIEWysłało M {magenta_status}")
        except Exception as e:
            self.logger.error(f"Błąd wysyłania komendy 'M' do RPi: {e}")

        # W Arduino: pin_status == True oznacza HIGH (zgaszone), False oznacza LOW (zapalone)
        if magenta_status is not None:
            physically_on = not magenta_status
            self.is_light_on = physically_on
            with self.config:
                self.config.last_magenta_pin_status = magenta_status
                self.config.is_light_on = physically_on

        # --- Obsługa ręcznego przycisku z Dashboardu ---
        auto_target = should_be_on and not lux_status
        if manual_override is not None:
            if manual_override == auto_target:
                with self.config:
                    self.config.manual_magenta_override = None
            else:
                if manual_override and (not self.is_light_on or magenta_status is True):
                    res = self._send_to_rpi("L")
                    if res and res.get("status") == "ok":
                        self.is_light_on = True
                        with self.config:
                            self.config.is_light_on = True
                            self.config.last_magenta_pin_status = False
                elif not manual_override and (self.is_light_on or magenta_status is False):
                    res = self._send_to_rpi("D")
                    if res and res.get("status") == "ok":
                        self.is_light_on = False
                        with self.config:
                            self.config.is_light_on = False
                            self.config.last_magenta_pin_status = True
                return

        if should_be_on and (not self.is_light_on or magenta_status) and not lux_status:
            self.logger.info(f"Harmonogram/Lux: Włączam światło magenta (lux: {current_lux})")
            res = self._send_to_rpi("L")
            if res and res.get("status") == "ok":
                self.is_light_on = True
                self.config.is_light_on = True
        # bylo  or lux_status   vvvvvv
        elif (not should_be_on and lux_status) and (self.is_light_on or magenta_status is False):
            self.logger.info(f"Harmonogram/Lux: Wyłączam światło magenta (lux: {current_lux}, harmonogram: {schedule_active})")
            res = self._send_to_rpi("D")
            if res and res.get("status") == "ok":
                self.is_light_on = False
                self.config.is_light_on = False

    def manage_lights(self, current_time: datetime):
        self.manage_light_by_lux(current_time, max_lux_threshold=500.0)

    def manage_pump(self, current_time: datetime):
        with self.config:
            start_hr = self.config.pump_start_hour
            duration_sec = self.config.pump_duration_seconds
            
        current_date = current_time.date()
        
        # Jeśli wybiła odpowiednia godzina, a dziś jeszcze nie podlewano
        if current_time.hour == start_hr and self.last_pump_date != current_date:
            self.logger.info(f"Harmonogram: Odpalam pompę na {duration_sec} sekund")
            self._send_to_rpi(f"P {duration_sec}")
            self.last_pump_date = current_date

    def read_from_sensors(self, add_to_database: bool = False) -> tuple[float, float, float]:
        temperature, humidity, light_intensity = 0.0, 0.0, 0.0
        
        # ODCZYT CZUJNIKÓW Z SIECI ZAMIAST Z KOMPUTERA
        res = self._send_to_rpi("R")
        
        if res and res.get("status") == "ok":
            try:
                # Malinka zwraca nam stringa "22.50,45.00,150.00" - musimy to rozdzielić
                data_string = res.get("response", "")
                parts = data_string.split(",")
                if len(parts) >= 3:
                    temperature = float(parts[0])
                    humidity = float(parts[1])
                    light_intensity = float(parts[2])
                    
                    with self.config:
                        self.config.last_temperature = temperature
                        self.config.last_humidity = humidity
                        self.config.last_light_intensity = light_intensity
                        self.config.last_sensor_reading_time = datetime.now()

                    # Natychmiastowa regulacja oświetlenia na podstawie nowego odczytu lux
                    self.manage_light_by_lux(datetime.now())
            except ValueError:
                self.logger.error("Błąd parsowania danych z czujników!")

        if add_to_database:
            measurement = Measurements(
                chamber_name=self.config.name,
                date=datetime.now(),
                temperature=temperature,
                humidity=humidity,
                light_intensity=light_intensity,
            )
            with SESSION() as session:
                session.add(measurement)
                session.commit()
        return temperature, humidity, light_intensity

    def take_photo(self):
        with self.config:
            self.config.is_camera_light_on = True
        try:
            self.config.raspberry.capture_photo()
        finally:
            with self.config:
                self.config.is_camera_light_on = False

class ChamberManager:
    def __init__(self, configs: dict[str, ChamberConfig]):
        self.chambers = {name: Chamber(config) for name, config in configs.items()}

    def scheduler_loop(self):
        while True:
            # TUTAJ TEŻ MUSI BYĆ SAMO datetime.now()
            current_time = datetime.now() 
            
            for chamber in self.chambers.values():
                # ...
                
                # Zależne od godziny
                chamber.manage_lights(current_time)
                chamber.manage_pump(current_time)
                
                # Zależne od interwału
                if current_time >= chamber.sensor_next_run:
                    chamber.read_from_sensors(add_to_database=True)
                    chamber.sensor_next_run = current_time + timedelta(seconds=chamber.config.sensor_delay)
                    
                if current_time >= chamber.camera_next_run:
                    chamber.take_photo()
                    chamber.camera_next_run = current_time + timedelta(seconds=chamber.config.camera_frequency)
            
            time.sleep(2) # Odpoczynek pętli