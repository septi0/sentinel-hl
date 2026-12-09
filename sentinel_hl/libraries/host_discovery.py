import socket
import asyncio
import re
from sentinel_hl.libraries.cmd_exec import CmdExec

class HostDiscovery:
    @classmethod
    async def get_ip_by_hostname(cls, hostname: str) -> str:
        # doesn't block the event loop while DNS is down
        loop = asyncio.get_running_loop()
        addresses = await asyncio.wait_for(loop.getaddrinfo(hostname, None, family=socket.AF_INET, type=socket.SOCK_STREAM), timeout=5)
        
        return addresses[0][4][0]
    
    @classmethod
    async def get_mac_by_ip(cls, ip: str) -> str:
        await CmdExec.ping(ip, count=1, timeout=5)
        
        # get MAC information from the neighbor table
        arp_result = await CmdExec.exec(['ip', 'neighbor', 'show', ip])
        
        # parse the output to extract the MAC address
        mac = re.search(r'([0-9a-fA-F]{2}:){5}([0-9a-fA-F]{2})', arp_result)
        
        if not mac:
            raise LookupError(f'MAC address not found in neighbor table for {ip}')
        
        return mac.group(0).upper()
