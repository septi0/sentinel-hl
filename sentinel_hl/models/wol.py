from pydantic import BaseModel, ConfigDict, Field, field_validator
from sentinel_hl.models.validators import check_ip

class WolModel(BaseModel):
    port: int = Field(default=9, ge=1, le=65535)
    broadcast: str = '255.255.255.255'

    model_config = ConfigDict(extra='forbid')

    @field_validator('broadcast')
    @classmethod
    def validate_broadcast(cls, value: str) -> str:
        return check_ip(value)
