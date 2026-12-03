"""Environment-only Supabase client for the portable Disaster DB read model."""
from __future__ import annotations
import os
from typing import Any

_supabase_client: Any = None

def get_supabase():
    """Construct the client on first actual query; never load a local config file."""
    global _supabase_client
    if _supabase_client is None:
        url = os.environ.get("SUPABASE_URL")
        key = os.environ.get("SUPABASE_SERVICE_ROLE_KEY") or os.environ.get("SUPABASE_ANON_KEY")
        if not url or not key:
            raise RuntimeError("Supabase config missing: set SUPABASE_URL and an authorized SUPABASE_SERVICE_ROLE_KEY or SUPABASE_ANON_KEY")
        from supabase import create_client
        from supabase.client import ClientOptions
        _supabase_client = create_client(url, key, options=ClientOptions(postgrest_client_timeout=120, schema="public"))
    return _supabase_client
