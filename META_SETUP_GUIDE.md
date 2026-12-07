# Meta Developer Setup Guide for Instagram AI Publishing

This guide walks you through setting up Meta Developer credentials to connect real Instagram accounts for automated reel publishing.

## Overview

Instagram AI uses the **Instagram Graph API** via Meta's official API using **Facebook Login**. This requires a Meta Developer app with proper configuration.

> **Important**: As of December 2026, Instagram Graph API v20.0 and v21.0 are deprecated. This project uses **v27.0**, the current stable version as of January 2027.

## Authentication Method

This project uses **Instagram Graph API with Facebook Login** (not Instagram Login). This is the only method that supports publishing reels to Business/Creator accounts.

**Login Method**: Facebook Login  
**API Type**: Instagram Graph API  
**Account Types**: Instagram Business or Creator accounts only

## Prerequisites

1. A personal Facebook account
2. Access to Instagram Business or Creator accounts
3. Basic familiarity with OAuth 2.0

## Step 1: Create a Meta Developer App

1. Go to [Meta for Developers](https://developers.facebook.com/)
2. Click **My Apps** → **Create App**
3. Select **Business** as the app type
4. Fill in your app details:
   - App name: `Instagram AI Publisher`
   - App contact email: Your email
5. Click **Create App ID**

## Step 2: Configure Instagram Graph API

1. In your app dashboard, go to **Products** → **Add Product**
2. Add **Instagram** (not Instagram Basic Display - that's for consumer apps)
3. Note the **App ID** and **App Secret** - you'll need these

## Step 3: Set Up OAuth Permissions

### Required Scopes for Publishing via Facebook Login

These scopes are **REQUIRED** for publishing content to Instagram:

| Scope | Purpose |
|-------|---------|
| `instagram_basic` | Read basic Instagram account data |
| `pages_manage_posts` | Create and manage Instagram posts |
| `pages_show_list` | Access the list of Pages you manage |
| `instagram_manage_insights` | Access Instagram Insights data |
| `pages_read_engagement` | Read Page engagement data |

### Configure Valid OAuth Redirect URIs

1. Go to **Settings** → **Basic**
2. Scroll to **Valid OAuth Redirect URIs**
3. Add your callback URL, e.g.:
   ```
   https://your-domain.com/auth/callback
   ```
   For development, you can use a localhost URL:
   ```
   http://localhost:8000/auth/callback
   ```

## Step 4: Instagram Account Requirements

### For Publishing Reels

Only **Business** or **Creator** Instagram accounts can publish via the Graph API.

**To check if your account is eligible:**

1. Go to Instagram Settings → **Account** → **Switch Account Type**
2. If you see "Switch to Professional Account", your account is personal
3. Switch to Business or Creator

**Verify account type:**
```bash
# After connecting your account, check the profile type
instagram: "business" or "creator"
```

### Link Instagram to a Facebook Page

Every Business/Creator Instagram account must be linked to a Facebook Page:

1. In Instagram, go to Settings → Account → **Linked Accounts**
2. Connect to a Facebook Page you manage
3. The Page must have Instagram as a connected Instagram account

**Your Facebook account must be an admin** of this Page.

## Step 5: Generate Access Token via OAuth Flow

### Using the OAuth Flow

The standard flow requires user interaction:

1. Generate authorization URL:
```python
from backend.accounts import OAuthManager, OAuthConfig

config = OAuthConfig(
    client_id="YOUR_APP_ID",
    client_secret="YOUR_APP_SECRET",
    redirect_uri="https://your-domain.com/auth/callback",
)
manager = OAuthManager(config)
auth_url = manager.get_authorization_url()
print(f"Visit this URL to authorize: {auth_url}")
```

2. Visit the URL, log in, and authorize the app
3. You'll be redirected to your callback URL with an authorization `code`
4. Exchange the code for tokens:
```python
token_info = manager.exchange_code(code, state)
```

### Using Facebook Graph API Explorer (for testing)

1. Go to [Graph API Explorer](https://developers.facebook.com/tools/explorer/)
2. Select your app
3. Set HTTP method to `POST`
4. Enter endpoint: `/oauth/access_token`
5. Add parameters:
   - `client_id`: Your App ID
   - `client_secret`: Your App Secret  
   - `grant_type`: `authorization_code`
   - `code`: The authorization code from the OAuth flow

> **Note**: The `client_credentials` grant only provides app-level tokens. For user-level tokens (required for publishing), you must use the OAuth authorization code flow.

## Step 6: Test Token Permissions

After getting an access token, verify it has the right permissions:

```python
from backend.accounts import OAuthManager, OAuthConfig, TokenExpiryChecker

config = OAuthConfig(
    client_id="YOUR_APP_ID",
    client_secret="YOUR_APP_SECRET",
    redirect_uri="https://your-domain.com/auth/callback",
)
manager = OAuthManager(config)

# Validate the token
validation = manager.validate_token("YOUR_ACCESS_TOKEN")
print(f"Token valid: {validation.get('valid')}")
print(f"Scopes: {validation.get('scopes', [])}")
```

## Step 7: Get Instagram User ID

```python
ig_user_id = manager.get_ig_account_id("YOUR_ACCESS_TOKEN")
print(f"Instagram User ID: {ig_user_id}")
```

This ID is what you'll use in your publishing configuration.

## API Version Reference

| Version | Status | Notes |
|---------|--------|-------|
| v27.0 | ✅ Current | Recommended for all new implementations |
| v26.0 | ✅ Supported | Will be deprecated Jan 2027 |
| v25.0 | ✅ Supported | |
| v24.0 | ✅ Supported | |
| v23.0 | ⚠️ Deprecated | Deprecated Jan 2026 |
| v22.0 | ⚠️ Deprecated | Deprecated Jan 2025-Jan 2026 |
| v21.0 | ❌ Deprecated | Deprecated Dec 2026 - use v27.0 |
| v20.0 | ❌ Deprecated | Deprecated - sunset passed |
| v19.0 | ❌ Deprecated | Deprecated - sunset passed |

## Troubleshooting

### Error: "App not configurable for this user"

Ensure:
- Your Facebook account is an **admin** of the Facebook Page connected to Instagram
- The Page has Instagram as a connected account

### Error: "Invalid OAuth access token"

Token may be:
- Expired (default 60 days)
- Revoked (reauthorize the app)
- Wrong token type (need user token, not app token)

### Error: "This Instagram account does not have a connected Facebook Page"

Solution:
1. Go to Instagram Settings → Account → Linked Accounts
2. Connect to a Facebook Page
3. Ensure the Page has the Instagram account connected
4. Verify you are an admin of the Page

### Error: "Media upload failed: INVALID_MEDIA"

Instagram rejects:
- Videos > 4GB
- Videos > 3 minutes (180 seconds)
- Formats not supported (MP4 recommended)

## Environment Variables

Set these environment variables before running:

```bash
export ACCOUNTS_ENCRYPTION_KEY="your-32-byte-base64-key"  # For token encryption
# Or let the app generate one and find it in data/.account_key
```

## OAuth Callback Implementation

For a complete implementation, you'll need an OAuth callback handler:

```python
from backend.accounts import AccountService, OAuthConfig

# Initialize
service = AccountService(
    oauth_config=OAuthConfig(
        client_id="YOUR_APP_ID",
        client_secret="YOUR_APP_SECRET",
        redirect_uri="https://your-domain.com/auth/callback",
    )
)

# In your callback endpoint:
def handle_callback(request):
    state = request.args.get('state')
    code = request.args.get('code')
    
    # Complete connection
    result = service.complete_connection(code=code, state=state)
    
    if result.valid:
        return f"Connected: {result.account_profile.handle}"
    else:
        return f"Error: {result.error_message}", 400
```

## Security Notes

- **Never** commit `.account_key` file or access tokens to version control
- Always validate the `state` parameter to prevent CSRF attacks
- Store tokens encrypted at rest (handled by this library)
- Rotate tokens before they expire (60-day default)

## Token Rotation

Access tokens expire after 60 days. Set up automatic refresh:

```python
# Refresh tokens before they expire
accounts = service.list_active_accounts()
for account in accounts:
    # Check if token needs refresh (60 min buffer)
    if TokenExpiryChecker.needs_refresh(account.token_expires_at, buffer_minutes=60):
        result = service._attempt_token_refresh(account)
        if not result.success:
            print(f"Token refresh failed for {account.handle}: {result.error_message}")
```

## Additional Resources

- [Instagram Graph API Documentation](https://developers.facebook.com/docs/instagram-api)
- [Instagram Authentication with Facebook Login](https://developers.facebook.com/docs/instagram-authentication)
- [Common Errors](https://developers.facebook.com/docs/instagram-api/guides/common-errors)
- [Rate Limits](https://developers.facebook.com/docs/graph-api/overview/rate-limiting)

## Version History

- **v27.0** (Jan 2027): Current stable - Updated from deprecated v21.0
- **v21.0** (Dec 2026): Deprecated - Sunset in January 2027
- **v20.0** (2024-2026): Deprecated - Sunset passed
- **v19.0** (2023-2025): Deprecated - Sunset passed