import pytest
from pydantic import ValidationError as PydanticValidationError

from netsot import InMemoryIdentityStore, scoped_natural_key
from netsot.errors import ValidationError
from netsot.models import IPAddress, Interface, Prefix, Ref, Site, VLAN


def test_extra_forbidden():
    with pytest.raises(PydanticValidationError):
        Site(name="x", bogus_field=1)


def test_trichotomy_states():
    unset = Site()
    assert "description" not in unset.model_fields_set
    clear = Site(description=None)
    assert "description" in clear.model_fields_set and clear.description is None
    value = Site(description="hi")
    assert value.description == "hi"
    assert unset.model_dump(exclude_unset=True).keys() == set()


def test_ip_and_prefix_validation():
    assert IPAddress(address="10.0.0.1/24").address == "10.0.0.1/24"
    with pytest.raises(PydanticValidationError):
        IPAddress(address="999.0.0.1/24")
    with pytest.raises(PydanticValidationError):
        Prefix(prefix="not-a-prefix")


def test_mac_normalized_and_validated():
    assert Interface(mac_address="aa-bb-cc-dd-ee-ff").mac_address == "AA:BB:CC:DD:EE:FF"
    with pytest.raises(PydanticValidationError):
        Interface(mac_address="zz")


def test_vid_range():
    with pytest.raises(PydanticValidationError):
        VLAN(vid=5000)


def test_ref_needs_identity():
    with pytest.raises(PydanticValidationError):
        Ref(entity_type="site")


def test_scoped_natural_keys():
    ip = IPAddress(address="10.0.0.1/24", vrf=Ref(entity_type="vrf", external_id="9"))
    assert scoped_natural_key("ipaddress", ip) == ("ipaddress", "9", "10.0.0.1/24")
    assert scoped_natural_key("vlan", VLAN(vid=15)) == ("vlan", "global", 15)
    with pytest.raises(ValidationError):
        scoped_natural_key("interface", Interface(name="eth0"))  # no device scope


def test_identity_store():
    s = InMemoryIdentityStore()
    s.put("nb1", "site", 1, "canon-1")
    assert s.get("nb1", "site", "1") == "canon-1"
    assert s.find_external("nb1", "site", "canon-1") == "1"
    s.delete("nb1", "site", "1")
    assert s.get("nb1", "site", "1") is None
