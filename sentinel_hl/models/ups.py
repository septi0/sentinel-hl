from pydantic import BaseModel, ConfigDict, Field

class UpsModel(BaseModel):
    name: str
    nut_id: str
    nut_host: str = '127.0.0.1'
    nut_port: int = Field(default=3493, ge=1, le=65535)
    hosts: list[str]

    model_config = ConfigDict(extra='forbid')
