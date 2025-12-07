from pydantic import BaseModel


class OperatingHoursCreate(BaseModel):
    weekday: int
    open_time: str
    close_time: str
    is_closed: bool = False


class OperatingHoursOut(BaseModel):
    id: int
    weekday: int
    open_time: str
    close_time: str
    is_closed: bool

    class Config:
        orm_mode = True
