import sys
sys.path.insert(0, 'D:/Instagram-AI')
from backend.accounts.config import get_oauth_config

def mask_secret(value: str, visible_chars: int = 4) -> str:
    """Mask a secret value, showing only first and last few characters."""
    if not value or len(value) <= visible_chars * 2:
        return '*' * len(value) if value else '(not set)'
    return f"{value[:visible_chars]}{'*' * (len(value) - visible_chars * 2)}{value[-visible_chars:]}"

def mask_url(url: str) -> str:
    """Mask URL, keeping domain visible but hiding sensitive parts."""
    if not url:
        return '(not set)'
    # Show scheme and domain, mask path/query
    from urllib.parse import urlparse
    parsed = urlparse(str(url))
    return f"{parsed.scheme}://{parsed.netloc}/***"

cfg = get_oauth_config()
print(f'client_id: {mask_secret(cfg.client_id)}')
print(f'redirect_uri: {mask_url(cfg.redirect_uri)}')
import os
print(f"db_url: {mask_secret(os.environ.get('DATABASE_URL', 'sqlite:///data/accounts.db'))}")