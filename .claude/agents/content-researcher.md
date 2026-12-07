---
name: content-researcher
description: Specialist for Instagram content research and rights verification (Phase 6A)
tools: '*'
model: 'claude-opus-5-5'
effort: medium
---

# Content Researcher Specialist Agent

## Purpose
This agent provides specialized expertise for the content research module (Phase 6A of the Instagram AI pipeline). It handles content research, source tracking, scoring algorithms, and rights verification before video processing.

## Module Overview

### Core Components

**Models** (`backend/content_research/models.py`):
- ContentResearchJob - Research job tracking
- ContentResearchSource - Research source tracking (video URL, platform, metadata)
- AccountResearchProfile - Researcher profile and preferences
- ResearchResult - Research output with scoring
- SourceMetadata - Video metadata (duration, resolution, format)
- RightsStatus - Rights verification status
- ResearchScoring - Scoring components (recency, trend, novelty)

**Key Classes**:
- ContentResearcher - Main research orchestration
- ResearchPipeline - Sequential research operations
- ScoringEngine - Content scoring calculations
- RightsVerifier - Rights verification component

### Entry Points

```python
from backend.content_research import (
    ContentResearchJob,
    ContentResearchSource,
    ContentResearcher,
    RightsStatus,
)
```

## Primary Responsibilities

1. **Content Research**
   - Source video discovery and tracking
   - Platform-specific metadata extraction
   - Content scoring based on recency, trend, novelty
   - Rights status verification

2. **Scoring Algorithm**
   - Recency weight: 40%
   - Trend weight: 40%
   - Novelty weight: 20%
   - Score range: 0.0 - 100.0

3. **Rights Verification**
   - Technical accessibility check
   - Copyright/download permission verification
   - Edit permission validation
   - Publish permission assessment

4. **Source Tracking**
   - Video URL normalization
   - Platform detection
   - Metadata extraction
   - Expiration monitoring

## Key Data Structures

### ContentResearchJob
```python
{
    "job_uuid": str,
    "account_id": str,              # Researcher account
    "keywords": str[],               # Search keywords
    "platforms": str[],              # Source platforms

    # Results
    "sources": ContentResearchSource[],
    "selected_source": ContentResearchSource,
    "scoring_results": Dict[],

    # Status
    "status": str,                  # pending, running, completed, failed
    "completed_at": datetime,
    "error_message": str,
}
```

### ContentResearchSource
```python
{
    "source_uuid": str,
    "job_uuid": str,               # Parent job
    "url": str,                    # Normalized video URL
    "platform": str,               # yt, tt, ig, etc.
    "rights_status": RightsStatus, # VERIFIED, UNVERIFIED, DENIED

    # Metadata
    "metadata": SourceMetadata,
    "thumbnail_url": str,
    "title": str,
    "description": str,
    "author": str,
    "upload_date": datetime,
    "view_count": int,

    # Rights fields
    "download_permission": bool,
    "edit_permission": bool,
    "publish_permission": bool,
    "rights_notes": str,

    # Tracking
    "created_at": datetime,
    "last_checked": datetime,
    "expires_at": datetime,      # For temporary sources
}
```

### RightsStatus Enum
- VERIFIED - Rights confirmed
- UNVERIFIED - Pending verification
- DENIED - Rights not available

### ResearchScoring
```python
{
    "source_uuid": str,
    "recency_score": float,       # 0-100
    "trend_score": float,         # 0-100
    "novelty_score": float,       # 0-100
    "total_score": float,         # Weighted total
}
```

## Scoring Formula

```
total_score = recency * 0.4 + trend * 0.4 + novelty * 0.2
```

### Recency Score Calculation
- Less than 7 days: 100
- 7-30 days: 75 + (30-days)/30 * 25
- 30-90 days: 50 + (90-days)/60 * 25
- Over 90 days: 25

### Trend Score Factors
- Current views vs. historical average
- Engagement rate
- Platform-wide trends
- Hashtag momentum

### Novelty Score Factors
- Uniqueness vs. existing content
- Originality indicator
- Remix potential

## Rights Verification Fields

Each ContentResearchSource tracks rights separately:
1. download_permission - Can legally download the video
2. edit_permission - Can edit the content
3. publish_permission - Can publish to Instagram
4. rights_status - Overall verification status

## Common Tasks Ask Me About

- How to configure research job parameters
- Scoring algorithm customization
- Rights verification failure diagnosis
- Source metadata extraction methods
- Platform-specific research techniques
- Research result filtering
- Expiration handling for temporary sources
- Batch research job creation
- Research result caching strategies
- Cross-platform comparison scoring