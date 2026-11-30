"""Types for the provider data used by the dashboard."""

from collections.abc import Sequence
from dataclasses import dataclass, field


@dataclass(frozen=True)
class City:
    name: str
    latitude: float
    longitude: float

    @property
    def id(self) -> str:
        return f"{self.latitude:.6f},{self.longitude:.6f}"


@dataclass(frozen=True)
class HourlyItem:
    time: str
    epoch: int | None = None
    temperature: float | None = None
    precipitation: float | None = None
    precipitation_probability: float | None = None
    icon: str | None = None


@dataclass(frozen=True)
class DailyItem:
    date: str
    high: float | None = None
    low: float | None = None
    precipitation: float | None = None
    precipitation_probability: float | None = None
    icon: str | None = None
    sunrise: str | None = None
    sunset: str | None = None
    sunrise_epoch: int | None = None
    sunset_epoch: int | None = None
    moon_phase: float | None = None
    hours: Sequence[HourlyItem] = field(default_factory=list)


@dataclass(frozen=True)
class Alert:
    event: str
    headline: str | None = None
    description: str | None = None
    onset: str | None = None
    ends: str | None = None
    ends_epoch: int | None = None


@dataclass(frozen=True)
class CurrentConditions:
    temperature: float | None = None
    feels_like: float | None = None
    humidity: float | None = None
    uv_index: float | None = None
    wind_speed: float | None = None
    wind_direction: float | None = None
    pressure: float | None = None
    pressure_change_3h: float | None = None
    dew_point: float | None = None
    cloud_cover: float | None = None
    visibility: float | None = None
    conditions: str | None = None
    icon: str | None = None


@dataclass(frozen=True)
class WeatherData:
    city: City
    timezone: str | None
    current: CurrentConditions
    days: Sequence[DailyItem]
    alerts: Sequence[Alert]
