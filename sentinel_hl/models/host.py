from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator
from sentinel_hl.models.validators import check_ip, check_mac

class HostModel(BaseModel):
    name: str
    hostname: str = ''
    ip: str = ''
    mac: str = ''
    ssh_user: str | None = None
    ssh_port: int | None = Field(default=None, ge=1, le=65535)
    wol_broadcast: str | None = None
    dependencies: list[str] = []
    
    model_config = ConfigDict(extra='forbid')
    
    @field_validator('ip', 'wol_broadcast')
    @classmethod
    def validate_ip(cls, value: str | None) -> str | None:
        return check_ip(value)
    
    @field_validator('mac')
    @classmethod
    def validate_mac(cls, value: str) -> str:
        return check_mac(value)
    
    @model_validator(mode='after')
    def validate_after(self) -> 'HostModel':
        # make sure we have hostname or ip
        if not self.hostname and not self.ip:
            raise ValueError("Either 'hostname' or 'ip' must be provided")
        
        return self
