"""Data contracts for every source, written as pydantic models.

A record that breaks its contract is not loaded. It goes to the reject log with the reason, so
nothing disappears silently and the source team can be told exactly what to fix.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from datetime import date, datetime
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, ValidationError, model_validator

EMAIL = r"^[^@\s]+@[^@\s]+\.[^@\s]+$"
Plan = Literal["starter", "pro", "business"]
Channel = Literal["Google Ads", "Meta", "LinkedIn", "Newsletter"]


class _Contract(BaseModel):
    model_config = ConfigDict(extra="ignore", str_strip_whitespace=True)


class Utm(_Contract):
    source: str | None = None
    medium: str | None = None
    campaign: str | None = None


class WebEvent(_Contract):
    event_id: str = Field(min_length=1)
    anonymous_id: str = Field(min_length=1)
    event_type: Literal["page_view", "pricing_view", "lead_capture", "trial_signup", "login"]
    ts: datetime
    url: str
    referrer: str = ""
    utm: Utm | None = None
    email: str | None = Field(default=None, pattern=EMAIL)

    @model_validator(mode="after")
    def identify_events_need_an_email(self) -> WebEvent:
        if self.event_type in ("lead_capture", "trial_signup", "login") and not self.email:
            raise ValueError(f"{self.event_type} event has no email")
        return self


class CrmContact(_Contract):
    contact_id: str
    email: str = Field(pattern=EMAIL)
    first_name: str | None = None
    last_name: str | None = None
    company: str | None = None
    company_size: str | None = None
    lifecycle_stage: Literal["lead", "trial", "customer", "churned"]
    created_at: datetime
    trial_started_at: datetime | None = None
    customer_since: datetime | None = None
    churned_at: datetime | None = None
    crm_source: str | None = None
    plan: Plan | None = None


class PaymentData(_Contract):
    charge_id: str
    customer_email: str = Field(pattern=EMAIL)
    amount: float = Field(gt=0)
    currency: Literal["CAD"]
    plan: Plan


class PaymentWebhook(_Contract):
    event_id: str
    type: Literal["charge.succeeded", "charge.refunded"]
    created: datetime
    data: PaymentData


class AdSpendRow(_Contract):
    date: date
    channel: Channel
    campaign: str
    impressions: int = Field(ge=0)
    clicks: int = Field(ge=0)
    spend: float = Field(ge=0)


@dataclass(frozen=True)
class Reject:
    source: str
    record_key: str | None
    reason: str
    payload: str


def _reason(err: ValidationError) -> str:
    first = err.errors()[0]
    where = ".".join(str(p) for p in first["loc"]) or "record"
    return f"{where}: {first['msg']}"[:300]


def validate(
    records: list[dict[str, Any]], model: type[_Contract], source: str, key: str
) -> tuple[list[Any], list[Reject]]:
    """Split records into valid models and rejects (with a reason)."""
    valid, rejects = [], []
    for raw in records:
        try:
            valid.append(model.model_validate(raw))
        except ValidationError as err:
            payload = json.dumps(raw, default=str)[:2000]
            rejects.append(Reject(source, str(raw.get(key)), _reason(err), payload))
    return valid, rejects
