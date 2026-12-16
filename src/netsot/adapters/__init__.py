"""Vendor adapters, one class per product. Registry: netsot.registry."""
from .netbox import NetBoxAdapter
from .nautobot import NautobotAdapter
from .infrahub import InfrahubAdapter
from .phpipam import PhpIpamAdapter
from .nipap import NipapAdapter
from .infoblox_nios import InfobloxNiosAdapter
from .infoblox_bloxone import InfobloxBloxOneAdapter
from .bluecat import BlueCatAdapter
from .efficientip import EfficientIpAdapter
from .micetro import MicetroAdapter
from .servicenow import ServiceNowCmdbAdapter
from .device42 import Device42Adapter
from .bmc_helix import BmcHelixAdapter
from .solarwinds import SolarWindsAdapter
from .oputils import OpUtilsAdapter
from .lansweeper import LansweeperAdapter
from .ralph import RalphAdapter
from .opendcim import OpenDcimAdapter
from .teemip import TeemIpAdapter
from .gestioip import GestioIpAdapter
from .ucmdb import UcmdbAdapter
from .jira_assets import JiraAssetsAdapter
from .netterrain import NetTerrainAdapter
from .suzieq import SuzieQAdapter
from .netdisco import NetdiscoAdapter
from .peeringdb import PeeringDbAdapter
from .generic import GenericRestAdapter
from .file_adapter import FileAdapter

__all__ = ["NetBoxAdapter", "NautobotAdapter", "InfrahubAdapter", "PhpIpamAdapter", "NipapAdapter", "InfobloxNiosAdapter", "InfobloxBloxOneAdapter", "BlueCatAdapter", "EfficientIpAdapter", "MicetroAdapter", "ServiceNowCmdbAdapter", "Device42Adapter", "BmcHelixAdapter", "SolarWindsAdapter", "OpUtilsAdapter", "LansweeperAdapter", "RalphAdapter", "OpenDcimAdapter", "TeemIpAdapter", "GestioIpAdapter", "UcmdbAdapter", "JiraAssetsAdapter", "NetTerrainAdapter", "SuzieQAdapter", "NetdiscoAdapter", "PeeringDbAdapter", "GenericRestAdapter", "FileAdapter"]
