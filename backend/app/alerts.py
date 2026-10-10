"""Simple rules engine. Change the numbers here to match your fish and storage type."""
MAX_TEMP_WARNING = 4.0    # deg C
MAX_TEMP_CRITICAL = 7.0   # deg C
MAX_HUMIDITY = 95.0       # percent
MIN_HUMIDITY = 70.0       # percent


def check_reading(room: str, temperature: float, humidity: float):
    """Returns a list of (level, message)."""
    found = []
    if temperature >= MAX_TEMP_CRITICAL:
        found.append(("critical", f"{room}: temperature {temperature:.1f}°C is far too high. Check the refrigeration now."))
    elif temperature >= MAX_TEMP_WARNING:
        found.append(("warning", f"{room}: temperature {temperature:.1f}°C is above the safe limit of {MAX_TEMP_WARNING}°C."))
    if humidity > MAX_HUMIDITY:
        found.append(("warning", f"{room}: humidity {humidity:.0f}% is too high."))
    elif humidity < MIN_HUMIDITY:
        found.append(("warning", f"{room}: humidity {humidity:.0f}% is too low."))
    return found
