#!/usr/bin/env python3
"""mint_video_linktwin.py — Compatibility alias forwarding to scripts/mint_video_link.py (G-17).

Maintains Zero-Click Lock (ONLY https://linktw.in/api/...; zero affiliate URL fetches).
"""
from __future__ import annotations

import sys
from pathlib import Path

_SCRIPTS_DIR = Path(__file__).resolve().parent
if str(_SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(_SCRIPTS_DIR))

from mint_video_link import (  # noqa: E402,F401
    DEFAULT_REGISTRY_PATH,
    LINKTWIN_API_ADD_URL,
    VALID_PLACEMENTS,
    VALID_PLATFORMS,
    ZeroClickGuardError,
    assert_linktwin_api_endpoint_only,
    extract_slug,
    load_api_key,
    main,
    mint_video_link,
    resolve_account_lens_target,
)

if __name__ == "__main__":
    raise SystemExit(main())
