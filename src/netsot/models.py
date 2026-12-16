"""Canonical model: core + DCIM/DDI/CMDB profile boundaries. Versioned, provisional
until a second adapter validates it (Plan v2.1).

PATCH trichotomy (exactly three states, no fourth):
  unset            -> field not in model_fields_set  -> omit, don't touch
  explicit None    -> field set to None              -> clear intent
  value            -> field set to a value           -> set it
Adapters translate clear intent to vendor clearing syntax (null, "", ...)
and raise typed Validation when clearing a non-nullable field.
"""
from __future__ import annotations

import ipaddress
import re
from datetime import datetime
from enum import Enum
from typing import Any, Generic, TypeVar

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

MODEL_VERSION = "0.1.0"


class Completeness(str, Enum):
    COMPLETE = "complete"
    PARTIAL = "partial"      # partial reads never reconcile/delete
    UNKNOWN = "unknown"
    FAILED = "failed"


class Ref(BaseModel):
    """Instance-local polymorphic reference. Never a nested vendor blob."""
    model_config = ConfigDict(extra="forbid")
    entity_type: str
    external_id: str | None = None       # opaque, may be unstable on rename
    natural_key: str | None = None       # scoped key rendered as string
    instance_id: str | None = None

    @model_validator(mode="after")
    def _need_identity(self):
        if self.external_id is None and self.natural_key is None:
            raise ValueError("Ref needs external_id or natural_key")
        return self

    def key(self) -> str:
        return self.external_id or self.natural_key or ""


class Provenance(BaseModel):
    model_config = ConfigDict(extra="forbid")
    source_instance_id: str
    observed_at: datetime
    field_origins: dict[str, str] = Field(default_factory=dict)  # field -> origin label


class CanonicalModel(BaseModel):
    model_config = ConfigDict(extra="forbid")
    model_version: str = MODEL_VERSION
    external_id: str | None = None
    provenance: Provenance | None = None
    # Vendor-only data, READ-ONLY by default: adapters never replay extensions
    # on write unless a field is explicitly allowlisted per adapter.
    extensions: dict[str, Any] = Field(default_factory=dict)
    # User custom fields declared in YAML mapping. Per-key trichotomy:
    # key absent = don't touch; key=None = clear intent; key=value = set.
    # Validated against YAML definitions by the mapping engine; unknown
    # canonical custom-field writes are rejected there.
    custom_fields: dict[str, Any] = Field(default_factory=dict)
    tags: list[str] | None = None
    description: str | None = None

    def set_fields(self) -> set[str]:
        return set(self.model_fields_set)


# ---------------- Core profile ----------------
class Site(CanonicalModel):
    name: str | None = None
    slug: str | None = None
    status: str | None = None
    tenant: Ref | None = None
    physical_address: str | None = None


class Location(CanonicalModel):
    name: str | None = None
    slug: str | None = None
    site: Ref | None = None
    parent: Ref | None = None
    status: str | None = None


class Device(CanonicalModel):
    name: str | None = None
    site: Ref | None = None
    location: Ref | None = None
    device_type: Ref | None = None
    role: Ref | None = None
    platform: Ref | None = None
    rack: Ref | None = None
    tenant: Ref | None = None
    status: str | None = None
    serial: str | None = None
    asset_tag: str | None = None
    primary_ip: Ref | None = None


class Interface(CanonicalModel):
    name: str | None = None
    device: Ref | None = None
    type: str | None = None
    enabled: bool | None = None
    mac_address: str | None = None
    mtu: int | None = None
    mode: str | None = None
    vlan: Ref | None = None
    parent: Ref | None = None

    @field_validator("mac_address")
    @classmethod
    def _mac(cls, v):
        if v is not None and not re.fullmatch(r"([0-9A-Fa-f]{2}[:-]){5}[0-9A-Fa-f]{2}", v):
            raise ValueError(f"invalid MAC address: {v!r}")
        return v.upper().replace("-", ":") if v else v


class IPAddress(CanonicalModel):
    address: str | None = None            # CIDR notation, e.g. 10.0.0.1/24
    status: str | None = None
    address_type: str | None = None       # static | reservation | lease | virtual
    role: str | None = None               # loopback | secondary | anycast | vip | ...
    dns_name: str | None = None
    dns_names: list[str] | None = None
    assigned_interface: Ref | None = None
    vrf: Ref | None = None
    tenant: Ref | None = None

    @field_validator("address")
    @classmethod
    def _addr(cls, v):
        if v is not None:
            ipaddress.ip_interface(v)     # raises on invalid
        return v


class Prefix(CanonicalModel):
    prefix: str | None = None             # CIDR network, e.g. 10.0.0.0/24
    status: str | None = None
    vrf: Ref | None = None
    site: Ref | None = None
    vlan: Ref | None = None
    tenant: Ref | None = None
    is_pool: bool | None = None

    @field_validator("prefix")
    @classmethod
    def _pfx(cls, v):
        if v is not None:
            ipaddress.ip_network(v, strict=False)
        return v


class IPRange(CanonicalModel):
    start_address: str | None = None
    end_address: str | None = None
    status: str | None = None
    vrf: Ref | None = None
    tenant: Ref | None = None


class VLAN(CanonicalModel):
    vid: int | None = Field(default=None, ge=1, le=4094)
    name: str | None = None
    status: str | None = None
    site: Ref | None = None
    vlan_group: Ref | None = None
    tenant: Ref | None = None


class VLANGroup(CanonicalModel):
    name: str | None = None
    slug: str | None = None
    scope: Ref | None = None


class VRF(CanonicalModel):
    name: str | None = None
    rd: str | None = None
    tenant: Ref | None = None
    enforce_unique: bool | None = None


class Tenant(CanonicalModel):
    name: str | None = None
    slug: str | None = None


class Tag(CanonicalModel):
    name: str | None = None
    slug: str | None = None
    color: str | None = None


class Provider(CanonicalModel):
    name: str | None = None
    slug: str | None = None
    asn: int | None = None


class Circuit(CanonicalModel):
    cid: str | None = None
    provider: Ref | None = None
    type: Ref | None = None
    status: str | None = None
    tenant: Ref | None = None


# ---------------- DCIM profile ----------------
class Manufacturer(CanonicalModel):
    name: str | None = None
    slug: str | None = None


class DeviceType(CanonicalModel):
    model: str | None = None
    slug: str | None = None
    manufacturer: Ref | None = None
    part_number: str | None = None
    u_height: float | None = None


class Platform(CanonicalModel):
    name: str | None = None
    slug: str | None = None
    manufacturer: Ref | None = None


class Rack(CanonicalModel):
    name: str | None = None
    site: Ref | None = None
    location: Ref | None = None
    status: str | None = None
    serial: str | None = None
    asset_tag: str | None = None
    tenant: Ref | None = None


class Cluster(CanonicalModel):
    name: str | None = None
    type: Ref | None = None
    status: str | None = None
    site: Ref | None = None
    tenant: Ref | None = None


class VirtualMachine(CanonicalModel):
    name: str | None = None
    cluster: Ref | None = None
    site: Ref | None = None
    platform: Ref | None = None
    tenant: Ref | None = None
    status: str | None = None
    vcpus: float | None = None
    memory_mb: int | None = None
    disk_gb: int | None = None


class InventoryItem(CanonicalModel):
    name: str | None = None
    device: Ref | None = None
    manufacturer: Ref | None = None
    part_id: str | None = None
    serial: str | None = None
    asset_tag: str | None = None


# ---------------- DDI profile (boundary models, minimal) ----------------
class DNSZone(CanonicalModel):
    name: str | None = None
    view: str | None = None


class DNSRecord(CanonicalModel):
    name: str | None = None
    zone: Ref | None = None
    record_type: str | None = None        # A | AAAA | CNAME | PTR | ...
    value: str | None = None
    ttl: int | None = None


class DHCPScope(CanonicalModel):
    name: str | None = None
    subnet: str | None = None


class DHCPReservation(CanonicalModel):
    mac_address: str | None = None
    ip_address: str | None = None
    scope: Ref | None = None
    hostname: str | None = None


class DHCPLease(CanonicalModel):
    mac_address: str | None = None
    ip_address: str | None = None
    scope: Ref | None = None
    hostname: str | None = None
    expires_at: datetime | None = None


# ---------------- CMDB profile (boundary model, minimal) ----------------
class ConfigurationItem(CanonicalModel):
    name: str | None = None
    ci_class: str | None = None
    attributes: dict[str, Any] = Field(default_factory=dict)


ENTITY_MODELS: dict[str, type[CanonicalModel]] = {
    "site": Site, "location": Location, "device": Device, "interface": Interface,
    "ipaddress": IPAddress, "prefix": Prefix, "iprange": IPRange,
    "vlan": VLAN, "vlangroup": VLANGroup, "vrf": VRF, "tenant": Tenant,
    "tag": Tag, "provider": Provider, "circuit": Circuit,
    "manufacturer": Manufacturer, "devicetype": DeviceType, "platform": Platform,
    "rack": Rack, "cluster": Cluster, "virtualmachine": VirtualMachine,
    "inventoryitem": InventoryItem,
    "dnszone": DNSZone, "dnsrecord": DNSRecord, "dhcpscope": DHCPScope,
    "dhcpreservation": DHCPReservation, "dhcplease": DHCPLease,
    "configurationitem": ConfigurationItem,
}

ENTITY_PROFILES: dict[str, list[str]] = {
    "core": ["site", "location", "device", "interface", "ipaddress", "prefix",
             "iprange", "vlan", "vlangroup", "vrf", "tenant", "tag",
             "provider", "circuit"],
    "dcim": ["manufacturer", "devicetype", "platform", "rack", "cluster",
             "virtualmachine", "inventoryitem"],
    "ddi": ["dnszone", "dnsrecord", "dhcpscope", "dhcpreservation", "dhcplease"],
    "cmdb": ["configurationitem"],
}

T = TypeVar("T", bound=CanonicalModel)


class ListResult(BaseModel, Generic[T]):
    model_config = ConfigDict(extra="forbid")
    items: list[T] = Field(default_factory=list)
    completeness: Completeness = Completeness.UNKNOWN
    total_count: int | None = None
