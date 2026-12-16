"""netsot — Network Source-of-Truth adapter module.

Core is framework-free. Optional API service: pip install netsot[api].
Nothing happens at import time.
"""
from .adapter import BaseAdapter
from .capabilities import (BulkSemantics, Capabilities, ConsistencyModel,
                           PaginationSemantics, UpdateSemantics)
from .config import AdapterConfig, Timeouts
from .errors import (AuthError, Conflict, NetsotError, NotFound, NotSupported,
                     OriginViolation, PermissionDenied, PreconditionFailed,
                     RateLimit, ServerError, TransportError, Validation,
                     ValidationError)
from .identity import InMemoryIdentityStore, IdentityStore, scoped_natural_key
from .models import (ENTITY_MODELS, ENTITY_PROFILES, MODEL_VERSION,
                     CanonicalModel, Completeness, ListResult, Provenance, Ref)
from .capabilities import ImplementationState, VerificationTier
from .mapping import (MappingEngine, MappingError, MappingHolder, MappingSet,
                      load_mapping_dict, load_mapping_text, load_mapping_yaml)
from .registry import (MANIFESTS, create_adapter, get_adapter_class,
                       get_manifest, list_manifests)
from .sync_facade import SyncAdapter, SyncPortal, make_sync
from .transport import HttpTransport

__version__ = "0.1.0"
__all__ = [n for n in dir() if not n.startswith("_")]
