from wakeonlan import send_magic_packet
from sentinel_hl.models.wol import WolModel
from sentinel_hl.models.host import HostModel

__all__ = ['WolService']

class WolService:
    def __init__(self, config: WolModel):
        self._config: WolModel = config
    
    def wake_host(self, host: HostModel) -> None:
        broadcast = host.wol_broadcast if host.wol_broadcast is not None else self._config.broadcast
        send_magic_packet(host.mac, ip_address=broadcast, port=self._config.port)
