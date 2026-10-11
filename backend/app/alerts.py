"""Alert rules. The limits can be changed from the Settings section of the website."""
DEFAULTS = {"warn_temp": 4.0, "crit_temp": 7.0, "max_hum": 95.0, "min_hum": 70.0}


def check_reading(room: str, temperature: float, humidity: float, limits=None):
    """Returns a list of (level, message)."""
    lim = limits or DEFAULTS
    found = []
    if temperature >= lim["crit_temp"]:
        found.append(("critical", f"{room}: temperature {temperature:.1f}°C is far too high. Check the refrigeration now."))
    elif temperature >= lim["warn_temp"]:
        found.append(("warning", f"{room}: temperature {temperature:.1f}°C is above the safe limit of {lim['warn_temp']:g}°C."))
    if humidity > lim["max_hum"]:
        found.append(("warning", f"{room}: humidity {humidity:.0f}% is too high."))
    elif humidity < lim["min_hum"]:
        found.append(("warning", f"{room}: humidity {humidity:.0f}% is too low."))
    return found