import time
import asyncio
import logging
from sentinel_hl.libraries.datastore import Datastore
from sentinel_hl.libraries.nut import Nut
from sentinel_hl.models.ups import UpsModel
from sentinel_hl.models.ups_units_policy import UpsUnitsPolicyModel
from sentinel_hl.services.host import HostService

__all__ = ['UpsService']

# rides out a NUT restart and leaves most of the battery
COMM_LOST_SHUTDOWN_AFTER = 120

class UpsService:
    def __init__(self, ups: UpsModel, hosts: list[HostService], policy: UpsUnitsPolicyModel, *, datastore: Datastore, logger: logging.Logger):
        self._ups: UpsModel = ups
        self._hosts: list[HostService] = hosts
        self._policy: UpsUnitsPolicyModel = policy
        
        self._datastore: Datastore = datastore
        self._logger: logging.Logger = logger
        
        self._nut: Nut = Nut(ups.nut_host, ups.nut_port, logger=logger)
        self._cache: dict = self._datastore.get(self._ups.name, {})
        
        self._wake_cooldown: float | None = None
        self._last_status: str | None = None
        self._comm_lost_since: float | None = None
        
        # still on battery or with hosts halted after a restart or reload
        if self._cache.get('onbatt') or self._cache.get('halted_hosts'):
            self._lock_hosts()
    
    @property
    def name(self) -> str:
        return self._ups.name
    
    async def poll(self) -> None:
        try:
            ups_data = await self._nut.get_ups_vars(self._ups.nut_id)
        except Exception as e:
            await self._handle_comm_lost(str(e) or type(e).__name__)
            return
        
        if self._comm_lost_since is not None:
            self._logger.info(f'Contact with UPS "{self._ups.name}" restored after {time.monotonic() - self._comm_lost_since:.0f}s')
            self._comm_lost_since = None
        
        status = ups_data['ups.status']
        
        if 'FSD' in status:
            await self._shutdown_hosts('UPS signals forced shutdown (FSD)')
        elif 'OB' in status:
            await self._handle_onbatt_status(ups_data)
        elif 'OL' in status:
            await self._handle_online_status()
    
    async def disconnect(self) -> None:
        await self._nut.disconnect()
    
    async def _handle_online_status(self) -> None:
        if self._last_status == 'OB':
            self._logger.info(f'UPS "{self._ups.name}" is back online')
        
        self._last_status = 'OL'
        
        if self._cache.pop('onbatt', None):
            self._persist_cache()
        
        if not self._cache.get('halted_hosts'):
            self._unlock_hosts()
            return
        
        now = time.monotonic()
        
        if self._wake_cooldown is None:
            self._wake_cooldown = now + self._policy.wake_cooldown
            self._logger.info(f'Waking up hosts after UPS is stable for {self._policy.wake_cooldown}s')
            return
        
        if self._wake_cooldown > now:
            self._logger.debug(f'UPS "{self._ups.name}" is in cooldown period')
            return
        
        self._wake_cooldown = None
        
        self._cache.pop('halted_hosts')
        self._persist_cache()
        self._logger.info(f'UPS "{self._ups.name}" was stable for {self._policy.wake_cooldown}s. Waking hosts')
        
        self._unlock_hosts()
        
        await asyncio.gather(*(self._wake_host(host) for host in self._hosts))
    
    async def _handle_onbatt_status(self, ups_data: dict) -> None:
        if self._last_status != 'OB':
            self._logger.info(f'UPS "{self._ups.name}" has switched to battery power')
        
        self._last_status = 'OB'
        self._wake_cooldown = None
        
        self._lock_hosts()
        
        charge = ups_data.get('battery.charge', 0)
        
        if not self._cache.get('onbatt'):
            self._cache['onbatt'] = (time.time(), charge)
            self._persist_cache()
        
        # the UPS's own low battery signal wins over the threshold
        if 'LB' in ups_data['ups.status']:
            await self._shutdown_hosts('UPS signals low battery (LB)')
            return
        
        unit = self._policy.shutdown_threshold_unit
        
        if unit == 's':
            current = self._get_battery_time_left(ups_data)
            
            if current is None or current > self._policy.shutdown_threshold:
                return
        else:
            current = charge
            
            if current > self._policy.shutdown_threshold:
                return
        
        await self._shutdown_hosts(f'battery below shutdown threshold {self._policy.shutdown_threshold}{unit} ({current}{unit})')
    
    async def _handle_comm_lost(self, reason: str) -> None:
        now = time.monotonic()
        
        if self._comm_lost_since is None:
            self._comm_lost_since = now
            self._logger.error(f'Lost contact with UPS "{self._ups.name}": {reason}')
        else:
            self._logger.debug(f'Still no contact with UPS "{self._ups.name}": {reason}')
        
        if not self._cache.get('onbatt'):
            return
        
        lost_for = now - self._comm_lost_since
        
        if lost_for < COMM_LOST_SHUTDOWN_AFTER:
            return
        
        await self._shutdown_hosts(f'no contact with the UPS for {lost_for:.0f}s while on battery')
    
    async def _shutdown_hosts(self, reason: str) -> None:
        self._lock_hosts()
        
        # a halted host seen up again was still booting when it was shut down
        back_up = {host.name for host in self._hosts if host.status == 'up' and not host.shutdown_in_progress}
        halted = set(self._cache.get('halted_hosts', [])) - back_up
        pending = [host for host in self._hosts if host.name not in halted]
        
        if not pending:
            return
        
        self._logger.warning(f'UPS "{self._ups.name}": {reason}. Shutting down: {", ".join(host.name for host in pending)}')
        
        results = await asyncio.gather(*(self._shutdown_host(host) for host in pending))
        
        # failed hosts stay pending for the next poll
        halted.update(host.name for host, done in zip(pending, results) if done)
        
        self._cache['halted_hosts'] = sorted(halted)
        self._persist_cache()
    
    async def _shutdown_host(self, host: HostService) -> bool:
        if not host.ip:
            self._logger.error(f'Cannot shut down host "{host.name}": no IP address known')
            return False
        
        try:
            if not await host.update_status():
                self._logger.info(f'Host "{host.name}" is already down')
                return True
            
            await host.shutdown()
        except Exception as e:
            self._logger.error(f'Error shutting down host "{host.name}": {e}')
            return False
        
        return True
    
    async def _wake_host(self, host: HostService) -> None:
        host.clear_wake_backoff()
        await host.try_wake()
    
    def _lock_hosts(self) -> None:
        for host in self._hosts:
            host.lock_wake(self._ups.name)
    
    def _unlock_hosts(self) -> None:
        for host in self._hosts:
            host.unlock_wake(self._ups.name)
    
    def _persist_cache(self) -> None:
        self._datastore.set(self._ups.name, self._cache)
    
    def _get_battery_time_left(self, ups_data: dict) -> float | None:
        onbatt_time, onbatt_charge = self._cache.get('onbatt', (0, 0))
        
        elapsed = time.time() - onbatt_time
        charge_used = onbatt_charge - ups_data.get('battery.charge', 0)
        
        if charge_used <= 0 or elapsed <= 0:
            return None
        
        # Calculate time left based on charge used and elapsed time
        drain_rate = charge_used / elapsed
        
        return round(ups_data.get('battery.charge', 0) / drain_rate, 2)
