import re
import ipaddress

def check_ip(value: str | None) -> str | None:
    if value:
        ipaddress.ip_address(value)
    
    return value

def check_mac(value: str) -> str:
    if value and not re.fullmatch(r'([0-9A-Fa-f]{2}[:-]){5}[0-9A-Fa-f]{2}', value):
        raise ValueError('must be a MAC address like 00:11:22:33:44:55')
    
    return value.upper()
