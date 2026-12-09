"""Royalty-free stock video auto-sourcer for Pexels and Pixabay.

Searches portrait HD MP4 clips by niche/keywords, downloads through the SSRF-safe
DownloadManager, and records USER_CONFIRMED_LICENSED rights in SourceRegistry.
"""

from __future__ import annotations

from dataclasses import dataclass
import os
from pathlib import Path
import shutil
from typing import Any, Dict, List, Optional

import httpx

from backend.source_manager.config import DownloadConfig
from backend.source_manager.download_manager import DownloadManager
from backend.source_manager.models import (
    AcquisitionMethod,
    AcquisitionStatus,
    DownloadPermission,
    EditPermission,
    Platform,
    PublishPermission,
    RightsStatus,
    TechnicalAccessibility,
    VideoSource,
)
from backend.source_manager.source_registry import SourceRegistry

DEFAULT_NICHE_QUERIES: Dict[str, List[str]] = {
    "lifestyle": ["cinematic city night", "aesthetic morning routine", "sunset clouds timelapse"],
    "fitness": ["gym workout athlete", "running sunrise sprint", "weightlifting training"],
    "cooking": ["chef cooking pan flame", "plating gourmet food", "fresh pasta preparation"],
    "tech": ["coding developer dark", "futuristic neon setup", "circuit technology macro"],
}


@dataclass
class StockAcquireResult:
    """Result of auto-acquiring a royalty-free stock video."""

    success: bool
    provider: str = ""
    local_path: Optional[Path] = None
    source_uuid: str = ""
    source_url: str = ""
    query: str = ""
    reason: str = ""


class StockVideoSourcer:
    """Auto-discovers & downloads royalty-free vertical videos from Pexels and Pixabay."""

    PEXELS_SEARCH_URL = "https://api.pexels.com/videos/search"
    PIXABAY_SEARCH_URL = "https://pixabay.com/api/videos/"

    def __init__(
        self,
        registry_path: str = "data/source_manager.db",
        download_config: Optional[DownloadConfig] = None,
    ):
        self.registry_path = registry_path
        self.registry = SourceRegistry(registry_path)
        self.dl_config = download_config or DownloadConfig()
        self.downloader = DownloadManager(self.dl_config, self.registry)

    def has_pexels_key(self) -> bool:
        return bool(os.environ.get("PEXELS_API_KEY", "").strip())

    def has_pixabay_key(self) -> bool:
        return bool(os.environ.get("PIXABAY_API_KEY", "").strip())

    def readiness(self) -> Dict[str, Any]:
        return {
            "pexels_configured": self.has_pexels_key(),
            "pixabay_configured": self.has_pixabay_key(),
            "ready": self.has_pexels_key() or self.has_pixabay_key(),
        }

    def _pick_pexels_file(self, video_files: List[Dict[str, Any]]) -> Optional[Dict[str, Any]]:
        mp4s = [f for f in video_files if str(f.get("file_type", "")).lower() == "video/mp4" and f.get("link")]
        if not mp4s:
            return None
        # Prefer portrait HD (~720-1080px wide) to avoid huge 4K downloads
        portrait = [f for f in mp4s if int(f.get("height") or 0) >= int(f.get("width") or 0)]
        pool = portrait or mp4s
        pool.sort(key=lambda f: abs(int(f.get("width") or 0) - 1080))
        return pool[0]

    def _pick_pixabay_file(self, videos_obj: Dict[str, Any]) -> Optional[str]:
        for quality in ("medium", "large", "small", "tiny"):
            entry = videos_obj.get(quality) or {}
            url = entry.get("url")
            if url:
                return url
        return None

    def search_pexels(self, query: str, per_page: int = 5) -> List[Dict[str, str]]:
        key = os.environ.get("PEXELS_API_KEY", "").strip()
        if not key:
            return []
        with httpx.Client(timeout=20.0) as client:
            resp = client.get(
                self.PEXELS_SEARCH_URL,
                headers={"Authorization": key},
                params={"query": query, "orientation": "portrait", "per_page": per_page},
            )
        if resp.status_code != 200:
            return []
        results: List[Dict[str, str]] = []
        for item in resp.json().get("videos", []):
            chosen = self._pick_pexels_file(item.get("video_files", []))
            if chosen:
                results.append(
                    {
                        "id": str(item.get("id", "")),
                        "url": chosen["link"],
                        "page_url": str(item.get("url", "")),
                        "author": str((item.get("user") or {}).get("name", "Pexels Creator")),
                    }
                )
        return results

    def search_pixabay(self, query: str, per_page: int = 5) -> List[Dict[str, str]]:
        key = os.environ.get("PIXABAY_API_KEY", "").strip()
        if not key:
            return []
        with httpx.Client(timeout=20.0) as client:
            resp = client.get(
                self.PIXABAY_SEARCH_URL,
                params={"key": key, "q": query, "video_type": "film", "per_page": per_page, "safesearch": "true"},
            )
        if resp.status_code != 200:
            return []
        results: List[Dict[str, str]] = []
        for item in resp.json().get("hits", []):
            url = self._pick_pixabay_file(item.get("videos", {}))
            if url:
                results.append(
                    {
                        "id": str(item.get("id", "")),
                        "url": url,
                        "page_url": str(item.get("pageURL", "")),
                        "author": str(item.get("user", "Pixabay Creator")),
                    }
                )
        return results

    def acquire_for_account(
        self,
        handle: str,
        niche: str,
        queries: Optional[List[str]] = None,
        providers: Optional[List[str]] = None,
        output_dir: Optional[Path] = None,
    ) -> StockAcquireResult:
        """Search enabled stock APIs, download first fresh video via DownloadManager, and record license."""
        norm_handle = handle.lstrip("@").lower()
        target_dir = output_dir or (Path("media/input") / norm_handle)
        target_dir.mkdir(parents=True, exist_ok=True)

        search_queries = queries or DEFAULT_NICHE_QUERIES.get(niche, DEFAULT_NICHE_QUERIES["lifestyle"])
        prov_order = providers or ["pexels", "pixabay"]

        available_provs = [
            p for p in prov_order
            if (p == "pexels" and self.has_pexels_key()) or (p == "pixabay" and self.has_pixabay_key())
        ]
        if not available_provs:
            return StockAcquireResult(
                success=False,
                reason="missing_api_key (set PEXELS_API_KEY or PIXABAY_API_KEY in .env)",
            )

        existing_names = {p.name for p in target_dir.glob("*.mp4")}

        for prov in available_provs:
            for query in search_queries:
                candidates = self.search_pexels(query) if prov == "pexels" else self.search_pixabay(query)
                for cand in candidates:
                    cid = cand["id"]
                    dest_path = target_dir / f"stock_{prov}_{cid}.mp4"
                    if dest_path.name in existing_names:
                        continue

                    source_uuid = f"stock-{prov}-{cid}-{norm_handle}"
                    source = VideoSource(
                        uuid=source_uuid,
                        source_url=cand["url"],
                        platform=Platform.DIRECT,
                        target_account=norm_handle,
                        technical_accessibility=TechnicalAccessibility.ACCESSIBLE,
                        rights_status=RightsStatus.USER_CONFIRMED_LICENSED,
                        download_permission=DownloadPermission.PERMITTED,
                        edit_permission=EditPermission.PERMITTED,
                        publish_permission=PublishPermission.PERMITTED,
                        rights_confirmed_by=f"{prov}_api",
                        rights_notes=f"{prov.title()} Royalty-Free License (author: {cand['author']}, ref: {cand['page_url']})",
                        acquisition_method=AcquisitionMethod.DIRECT_DOWNLOAD,
                        acquisition_status=AcquisitionStatus.DOWNLOADING,
                        metadata={"provider": prov, "query": query, "stock_id": cid, "author": cand["author"]},
                    )
                    dl_res = self.downloader.download(source)
                    if not dl_res.success or not dl_res.local_path or not dl_res.local_path.exists():
                        continue

                    shutil.move(str(dl_res.local_path), str(dest_path))
                    source.local_path = dest_path
                    source.file_size_bytes = dest_path.stat().st_size
                    source.file_hash_sha256 = dl_res.file_hash_sha256
                    source.original_filename = dest_path.name
                    source.acquisition_status = AcquisitionStatus.COMPLETED
                    try:
                        self.registry.add(source)
                    except Exception:
                        pass

                    return StockAcquireResult(
                        success=True,
                        provider=prov,
                        local_path=dest_path,
                        source_uuid=source_uuid,
                        source_url=cand["url"],
                        query=query,
                    )

        return StockAcquireResult(success=False, reason="no_fresh_stock_clips_found")
