import sys
sys.path.insert(0, 'D:/Instagram-AI')
from backend.accounts.config import get_oauth_config
cfg = get_oauth_config()
print(f'client_id: {cfg.client_id}')
print(f'redirect_uri: {cfg.redirect_uri}')
print(f'db_url: {cfg.database_url}')