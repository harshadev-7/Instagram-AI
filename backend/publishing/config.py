"""Configuration for Instagram Publishing module.

This module consolidates all publishing-related configuration including
API endpoints, version, storage adapters, and daily publish limits.
"""

import os
from pathlib import Path
from typing import Optional, Dict, Any, Protocol, Literal
from dataclasses import dataclass, field
from pydantic import BaseModel, Field, field_validator
from enum import Enum

from .models import APIVersion


class StorageType(str, Enum):
    """Supported storage adapter types."""
    LOCAL_NGROK = "local_ngrok"
    S3 = "s3"
    R2 = "r2"
    AZURE_BLOB = "azure_blob"
    GOOGLE_CLOUD = "google_cloud"


@dataclass
class StorageConfig:
    """Configuration for a storage adapter."""
    type: StorageType
    # Common settings
    base_url: str  # Public HTTPS base URL (e.g., https://xxx.ngrok.io, https://bucket.s3.region.amazonaws.com)

    # S3/R2 specific
    bucket: Optional[str] = None
    region: Optional[str] = None
    access_key_id: Optional[str] = None
    secret_access_key: Optional[str] = None
    endpoint_url: Optional[str] = None  # For R2/custom S3

    # Azure Blob specific
    account_name: Optional[str] = None
    account_key: Optional[str] = None
    container: Optional[str] = None

    # GCS specific
    project_id: Optional[str] = None
    credentials_path: Optional[str] = None

    def to_dict(self) -> Dict[str, Any]:
        """Convert to dictionary for serialization."""
        return {
            'type': self.type.value,
            'base_url': self.base_url,
            'bucket': self.bucket,
            'region': self.region,
            'access_key_id': self.access_key_id,
            'secret_access_key': self.secret_access_key,
            'endpoint_url': self.endpoint_url,
            'account_name': self.account_name,
            'account_key': self.account_key,
            'container': self.container,
            'project_id': self.project_id,
            'credentials_path': self.credentials_path,
        }

    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> 'StorageConfig':
        """Create from dictionary."""
        return cls(
            type=StorageType(data['type']),
            base_url=data['base_url'],
            bucket=data.get('bucket'),
            region=data.get('region'),
            access_key_id=data.get('access_key_id'),
            secret_access_key=data.get('secret_access_key'),
            endpoint_url=data.get('endpoint_url'),
            account_name=data.get('account_name'),
            account_key=data.get('account_key'),
            container=data.get('container'),
            project_id=data.get('project_id'),
            credentials_path=data.get('credentials_path'),
        )


class PublishingConfig(BaseModel):
    """Main publishing configuration.

    This consolidates all configuration for the publishing module.
    """

    # Instagram Graph API settings (single source of truth)
    api_base_url: str = Field(default="https://graph.facebook.com")
    api_version: APIVersion = Field(default=APIVersion.LATEST)

    # Storage adapter for video uploads
    storage: Optional[StorageConfig] = None

    # Daily publish limits
    daily_publish_cap: int = Field(default=25, ge=1, le=100)
    respect_api_content_publishing_limit: bool = Field(default=True)

    # Timeout settings
    upload_timeout_seconds: int = Field(default=300, ge=30)
    validation_timeout_seconds: int = Field(default=600, ge=60)
    polling_interval_seconds: int = Field(default=15, ge=5)

    # Video validation
    max_video_size_gb: float = Field(default=4.0, ge=0.1, le=4.0)
    max_reel_duration_seconds: int = Field(default=180, ge=15, le=900)
    supported_extensions: list[str] = Field(default=['.mp4', '.mov', '.webm', '.mkv', '.avi'])

    # Retry settings
    max_upload_attempts: int = Field(default=3, ge=1, le=10)
    base_retry_delay_seconds: float = Field(default=1.0, ge=0.1, le=10.0)
    max_retry_delay_seconds: float = Field(default=60.0, ge=1.0, le=300.0)
    retry_exponential_base: float = Field(default=2.0, ge=1.0, le=5.0)

    # SSL validation
    validate_ssl: bool = Field(default=True)

    @field_validator('api_base_url')
    @classmethod
    def validate_api_base_url(cls, v: str) -> str:
        """Validate API base URL."""
        if not v.startswith(('https://', 'http://')):
            raise ValueError("API base URL must start with http:// or https://")
        return v.rstrip('/')

    @classmethod
    def load_from_env(cls) -> 'PublishingConfig':
        """Load configuration from environment variables.

        Environment variables:
        - INSTAGRAM_API_BASE_URL: API base URL (default: https://graph.facebook.com)
        - INSTAGRAM_API_VERSION: API version (default: v27.0)
        - INSTAGRAM_STORAGE_TYPE: Storage type (local_ngrok, s3, r2, etc.)
        - INSTAGRAM_STORAGE_BASE_URL: Public HTTPS base URL for storage
        - INSTAGRAM_STORAGE_BUCKET: S3/R2 bucket name
        - INSTAGRAM_STORAGE_REGION: S3/R2 region
        - INSTAGRAM_STORAGE_ACCESS_KEY: S3/R2 access key
        - INSTAGRAM_STORAGE_SECRET_KEY: S3/R2 secret key
        - INSTAGRAM_STORAGE_ENDPOINT: Custom S3 endpoint (for R2)
        - INSTAGRAM_DAILY_PUBLISH_CAP: Daily publish limit (default: 25)
        - INSTAGRAM_MAX_VIDEO_SIZE_GB: Max video size in GB (default: 4)
        - INSTAGRAM_MAX_REEL_DURATION: Max reel duration in seconds (default: 180)
        """
        # Load storage config if environment variables are set
        storage = None
        storage_type = os.environ.get('INSTAGRAM_STORAGE_TYPE')
        if storage_type:
            try:
                storage = StorageConfig(
                    type=StorageType(storage_type),
                    base_url=os.environ.get('INSTAGRAM_STORAGE_BASE_URL', ''),
                    bucket=os.environ.get('INSTAGRAM_STORAGE_BUCKET'),
                    region=os.environ.get('INSTAGRAM_STORAGE_REGION'),
                    access_key_id=os.environ.get('INSTAGRAM_STORAGE_ACCESS_KEY'),
                    secret_access_key=os.environ.get('INSTAGRAM_STORAGE_SECRET_KEY'),
                    endpoint_url=os.environ.get('INSTAGRAM_STORAGE_ENDPOINT'),
                )
            except Exception:
                pass  # Invalid storage config, will use defaults

        return cls(
            api_base_url=os.environ.get('INSTAGRAM_API_BASE_URL', 'https://graph.facebook.com'),
            api_version=APIVersion(os.environ.get('INSTAGRAM_API_VERSION', 'v27.0')),
            storage=storage,
            daily_publish_cap=int(os.environ.get('INSTAGRAM_DAILY_PUBLISH_CAP', '25')),
            max_video_size_gb=float(os.environ.get('INSTAGRAM_MAX_VIDEO_SIZE_GB', '4.0')),
            max_reel_duration_seconds=int(os.environ.get('INSTAGRAM_MAX_REEL_DURATION', '180')),
            validate_ssl=os.environ.get('INSTAGRAM_VALIDATE_SSL', 'true').lower() == 'true',
        )

    def get_storage_adapter(self) -> Optional['StorageAdapter']:
        """Get the configured storage adapter instance."""
        if not self.storage:
            return None
        return get_storage_adapter(self.storage)


class StorageAdapter(Protocol):
    """Protocol for storage adapters."""

    def upload_file(self, local_path: Path, remote_name: str) -> str:
        """Upload a file and return the public HTTPS URL.

        Args:
            local_path: Path to local file.
            remote_name: Name to use for the remote file.

        Returns:
            Public HTTPS URL of the uploaded file.
        """
        ...

    def delete_file(self, remote_name: str) -> bool:
        """Delete a file from storage.

        Args:
            remote_name: Name of the remote file.

        Returns:
            True if deleted successfully.
        """
        ...


def get_storage_adapter(config: StorageConfig) -> Optional[StorageAdapter]:
    """Get storage adapter instance based on configuration.

    Args:
        config: Storage configuration.

    Returns:
        Storage adapter instance or None if type not supported.
    """
    if config.type == StorageType.LOCAL_NGROK:
        return LocalNgrokAdapter(config)
    elif config.type == StorageType.S3:
        return S3Adapter(config)
    elif config.type == StorageType.R2:
        return R2Adapter(config)
    elif config.type == StorageType.AZURE_BLOB:
        return AzureBlobAdapter(config)
    elif config.type == StorageType.GOOGLE_CLOUD:
        return GoogleCloudAdapter(config)
    return None


class LocalNgrokAdapter:
    """Storage adapter for local development with ngrok.

    This serves files from a local directory via ngrok tunnel.
    The base_url should be the ngrok HTTPS URL (e.g., https://xxx.ngrok.io)
    """

    def __init__(self, config: StorageConfig):
        self.config = config
        self.local_dir = Path("media/uploads/publish")
        self.local_dir.mkdir(parents=True, exist_ok=True)

    def upload_file(self, local_path: Path, remote_name: str) -> str:
        """Copy file to local directory and return ngrok URL."""
        import shutil
        dest = self.local_dir / remote_name
        shutil.copy2(local_path, dest)
        return f"{self.config.base_url.rstrip('/')}/{remote_name}"

    def delete_file(self, remote_name: str) -> bool:
        """Delete file from local directory."""
        try:
            (self.local_dir / remote_name).unlink(missing_ok=True)
            return True
        except Exception:
            return False


class S3Adapter:
    """Storage adapter for AWS S3."""

    def __init__(self, config: StorageConfig):
        self.config = config
        self._client = None

    def _get_client(self):
        """Lazy-load boto3 client."""
        if self._client is None:
            import boto3
            self._client = boto3.client(
                's3',
                region_name=self.config.region,
                aws_access_key_id=self.config.access_key_id,
                aws_secret_access_key=self.config.secret_access_key,
                endpoint_url=self.config.endpoint_url,
            )
        return self._client

    def upload_file(self, local_path: Path, remote_name: str) -> str:
        """Upload file to S3 and return public URL."""
        client = self._get_client()
        key = f"uploads/{remote_name}"
        client.upload_file(
            str(local_path),
            self.config.bucket,
            key,
            ExtraArgs={'ACL': 'public-read', 'ContentType': 'video/mp4'}
        )
        # Construct public URL
        if self.config.endpoint_url:
            return f"{self.config.endpoint_url.rstrip('/')}/{self.config.bucket}/{key}"
        return f"https://{self.config.bucket}.s3.{self.config.region}.amazonaws.com/{key}"

    def delete_file(self, remote_name: str) -> bool:
        """Delete file from S3."""
        try:
            self._get_client().delete_object(
                Bucket=self.config.bucket,
                Key=f"uploads/{remote_name}"
            )
            return True
        except Exception:
            return False


class R2Adapter(S3Adapter):
    """Storage adapter for Cloudflare R2 (S3-compatible)."""

    def upload_file(self, local_path: Path, remote_name: str) -> str:
        """Upload file to R2 and return public URL."""
        client = self._get_client()
        key = f"uploads/{remote_name}"
        client.upload_file(
            str(local_path),
            self.config.bucket,
            key,
            ExtraArgs={'ContentType': 'video/mp4'}
        )
        # R2 public URL format
        return f"{self.config.base_url.rstrip('/')}/{key}"

    def delete_file(self, remote_name: str) -> bool:
        """Delete file from R2."""
        try:
            self._get_client().delete_object(
                Bucket=self.config.bucket,
                Key=f"uploads/{remote_name}"
            )
            return True
        except Exception:
            return False


class AzureBlobAdapter:
    """Storage adapter for Azure Blob Storage."""

    def __init__(self, config: StorageConfig):
        self.config = config
        self._client = None

    def _get_client(self):
        """Lazy-load Azure blob client."""
        if self._client is None:
            from azure.storage.blob import BlobServiceClient
            self._client = BlobServiceClient(
                account_url=f"https://{self.config.account_name}.blob.core.windows.net",
                credential=self.config.account_key,
            )
        return self._client

    def upload_file(self, local_path: Path, remote_name: str) -> str:
        """Upload file to Azure Blob and return public URL."""
        client = self._get_client()
        blob_client = client.get_blob_client(
            container=self.config.container,
            blob=f"uploads/{remote_name}"
        )
        with open(local_path, 'rb') as data:
            blob_client.upload_blob(data, overwrite=True, content_type='video/mp4')
        return f"https://{self.config.account_name}.blob.core.windows.net/{self.config.container}/uploads/{remote_name}"

    def delete_file(self, remote_name: str) -> bool:
        """Delete file from Azure Blob."""
        try:
            client = self._get_client()
            blob_client = client.get_blob_client(
                container=self.config.container,
                blob=f"uploads/{remote_name}"
            )
            blob_client.delete_blob()
            return True
        except Exception:
            return False


class GoogleCloudAdapter:
    """Storage adapter for Google Cloud Storage."""

    def __init__(self, config: StorageConfig):
        self.config = config
        self._client = None

    def _get_client(self):
        """Lazy-load GCS client."""
        if self._client is None:
            from google.cloud import storage
            if self.config.credentials_path:
                self._client = storage.Client.from_service_account_json(self.config.credentials_path)
            else:
                self._client = storage.Client(project=self.config.project_id)
        return self._client

    def upload_file(self, local_path: Path, remote_name: str) -> str:
        """Upload file to GCS and return public URL."""
        client = self._get_client()
        bucket = client.bucket(self.config.bucket)
        blob = bucket.blob(f"uploads/{remote_name}")
        blob.upload_from_filename(str(local_path), content_type='video/mp4')
        blob.make_public()
        return blob.public_url

    def delete_file(self, remote_name: str) -> bool:
        """Delete file from GCS."""
        try:
            client = self._get_client()
            bucket = client.bucket(self.config.bucket)
            blob = bucket.blob(f"uploads/{remote_name}")
            blob.delete()
            return True
        except Exception:
            return False