#!/usr/bin/env python3
# Battery light on LED B (class device r36:power, gpio2 pin 13; the dtb makes it a normal LED that starts ON, the old exported gpio number 77 does not exist on kernel 7).
# Owner rule 2026-12-04: both lights are OFF in normal use. LED B: OFF above 20 %, solid ON at 16-20 %, blinks every second at 15 % or less (save your game).
# While the battery is charging (any /sys/class/power_supply/*/status says Charging) the light stays OFF: the charger already shows its own state and a lit light would
# look like a low battery. The script turns the light off as soon as it starts (the dtb default is on), and never exits: a missing LED or battery file only means it
# waits (batt_led.service restarted the old script every 2 s because it crashed on the missing gpio file).
# Test overrides: R36_LED_POWER (brightness file), R36_BATT (capacity file), R36_STATUS (status file), R36_ONCE=1 (one pass, no sleep).
import glob, os, time

LED = os.environ.get("R36_LED_POWER", "/sys/class/leds/r36:power/brightness")
BATT = os.environ.get("R36_BATT", "")
STATUS = os.environ.get("R36_STATUS", "")
ONCE = os.environ.get("R36_ONCE") == "1"


def capacity():
    paths = [BATT] if BATT else ["/sys/class/power_supply/battery/capacity"] + sorted(glob.glob("/sys/class/power_supply/*/capacity"))
    for p in paths:
        try:
            return int(open(p).read())
        except (OSError, ValueError):
            pass
    return None


def charging():
    paths = [STATUS] if STATUS else sorted(glob.glob("/sys/class/power_supply/*/status"))
    for p in paths:
        try:
            if open(p).read().strip() == "Charging":
                return True
        except OSError:
            pass
    return False


def led_get():
    try:
        return 1 if int(open(LED).read()) else 0
    except (OSError, ValueError):
        return None


def led_set(v):
    try:
        with open(LED, "w") as f:
            f.write(str(v))
    except OSError:
        pass


while True:
    cur = led_get()
    if cur is None:
        wait = 1                      # LED not there yet: try again soon, never crash
    else:
        cap = capacity()
        if cap is None or charging() or cap > 20:
            if cur:
                led_set(0)            # off in normal use, while charging, and when the gauge is unreadable
            wait = 10
        elif cap <= 15:
            led_set(0 if cur else 1)
            wait = 1
        else:                         # 16-20 %
            if not cur:
                led_set(1)
            wait = 10
    if ONCE:
        break
    time.sleep(wait)
