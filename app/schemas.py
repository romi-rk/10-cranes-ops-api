"""Request and response models. Validation here returns 422 before any SQL runs."""
from datetime import datetime
from typing import Literal, Optional

from pydantic import BaseModel, Field, field_validator


class Crane(BaseModel):
    crane_id: str
    name: str
    manufacturer: str
    model: str
    serial_no: Optional[str]
    rated_capacity_kg: int
    location: Optional[str]


class TestCycle(BaseModel):
    cycle_id: int
    crane_id: str
    load_kg: int
    sway_control: bool
    description: Optional[str]


class Transport(BaseModel):
    transport_id: int
    crane_id: str
    cycle_id: int
    load_kg: int
    sway_control: bool
    direction: Literal["AB", "BA"]
    started_at: datetime
    ended_at: datetime
    duration_s: float
    samples: int
    max_sway_rad: float
    arrival_sway_rad: Optional[float]
    peak_bridge_torque: float
    peak_trolley_torque: float
    peak_hoist_torque: float
    mean_load_t: float
    alarm_share: float
    is_valid: bool


class Page(BaseModel):
    total: int
    limit: int
    offset: int
    items: list


class TelemetrySample(BaseModel):
    ts: datetime
    cycle_id: Optional[int] = None
    alarm: bool = False
    bridge_speed_pct: float = Field(0, ge=-150, le=150)
    trolley_speed_pct: float = Field(0, ge=-150, le=150)
    hoist_speed_pct: float = Field(0, ge=-150, le=150)
    bridge_pos_m: Optional[float] = None
    trolley_pos_m: Optional[float] = None
    hoist_pos_m: Optional[float] = None
    bridge_rope_angle_rad: Optional[float] = Field(None, ge=-1.5, le=1.5)
    trolley_rope_angle_rad: Optional[float] = Field(None, ge=-1.5, le=1.5)
    bridge_torque: Optional[float] = None
    trolley_torque: Optional[float] = None
    hoist_torque: Optional[float] = None
    load_tare_t: Optional[float] = Field(None, ge=-1, le=50)

    @field_validator("ts")
    @classmethod
    def must_have_timezone(cls, v: datetime) -> datetime:
        if v.tzinfo is None:
            raise ValueError("timestamp must include a timezone, e.g. 2026-12-03T10:00:00Z")
        return v


class TelemetryBatch(BaseModel):
    samples: list[TelemetrySample] = Field(min_length=1, max_length=5000)


class EventIn(BaseModel):
    ts: datetime
    event_type: Literal["fault", "inspection", "maintenance", "overload", "note"]
    severity: int = Field(1, ge=1, le=5)
    description: str = Field(min_length=3, max_length=500)


class Event(EventIn):
    event_id: int
    crane_id: str
    created_at: datetime
