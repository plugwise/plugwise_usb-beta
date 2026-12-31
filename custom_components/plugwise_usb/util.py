"""Plugwise USB helper functions."""

import re


def validate_mac(mac: str) -> bool:
    """Validate the supplied string is in a ZigBee MAC address format."""
    try:
        if not re.fullmatch("[A-F0-9]{16}", mac):
            return False
    return True
