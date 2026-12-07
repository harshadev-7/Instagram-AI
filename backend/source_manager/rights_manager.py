"""Rights management workflow for the Instagram AI Source Manager.

This module provides the interactive rights confirmation workflow,
where each permission type (download, edit, publish) is confirmed
independently.
"""

from datetime import datetime
from typing import Optional, Dict, Any, Protocol, List
from dataclasses import dataclass

from .models import (
    RightsStatus, DownloadPermission, EditPermission, PublishPermission,
    AcquisitionMethod, AcquisitionStatus, VideoSource
)
from .source_registry import SourceRegistry
from .config import Config


class RightsConfirmationChoice:
    """Choices for rights confirmation prompts."""
    # Rights status
    OWNER_OWN = "own"
    OWNER_LICENSED = "licensed"
    THIRD_PARTY = "third_party"
    DENIED = "denied"

    # Download permission
    DOWNLOAD_PERMITTED = "permitted"
    DOWNLOAD_MANUAL = "manual"
    DOWNLOAD_NOT_PERMITTED = "not_permitted"

    # Edit permission
    EDIT_PERMITTED = "permitted"
    EDIT_NOT_PERMITTED = "not_permitted"

    # Publish permission
    PUBLISH_PERMITTED = "permitted"
    PUBLISH_NOT_PERMITTED = "not_permitted"


@dataclass
class RightsWorkflowResult:
    """Result of the rights confirmation workflow."""
    success: bool
    source: VideoSource
    action_required: Optional[str] = None  # 'manual_upload', 'download', 'rejected'


class RightsManager:
    """Manages the rights confirmation workflow for video sources."""

    def __init__(self, registry: SourceRegistry, config: Config):
        """Initialize the rights manager.

        Args:
            registry: Source registry for persistence.
            config: Application configuration.
        """
        self.registry = registry
        self.config = config

    def get_confirmation_prompt(self, permission_type: str) -> str:
        """Get the prompt text for a permission type.

        Args:
            permission_type: One of 'rights_status', 'download_permission',
                          'edit_permission', 'publish_permission'.

        Returns:
            Prompt text for the user.
        """
        prompts = {
            'rights_status': (
                "What is the rights status of this content?\n"
                "1. Own (I created this or have full ownership)\n"
                "2. Licensed (I have permission/license to use this)\n"
                "3. Third-party public (Publicly available, rights unclear)\n"
                "4. Denied (I do not have permission)\n\n"
                "Select [1-4]: "
            ),
            'download_permission': (
                "Download permission - Can this video be downloaded?\n"
                "1. Permitted (Official download option available)\n"
                "2. Manual (I will manually provide the file)\n"
                "3. Not permitted (Download is restricted/forbidden)\n\n"
                "Select [1-3]: "
            ),
            'edit_permission': (
                "Edit permission - Are derivative works (edits, transformations) allowed?\n"
                "1. Permitted (I can edit this content)\n"
                "2. Not permitted (Cannot edit, derivative works forbidden)\n\n"
                "Select [1-2]: "
            ),
            'publish_permission': (
                "Publish permission - Can this edited content be published to Instagram?\n"
                "1. Permitted (Can republish/repurpose this content)\n"
                "2. Not permitted (Cannot publish this content)\n\n"
                "Select [1-2]: "
            )
        }
        return prompts.get(permission_type, "")

    def run_workflow(
        self,
        source_uuid: str,
        input_func: Optional[callable] = None,
        output_func: Optional[callable] = None
    ) -> RightsWorkflowResult:
        """Run the interactive rights confirmation workflow.

        This workflow confirms EACH permission independently, allowing
        granular control over the acquisition process.

        Args:
            source_uuid: UUID of the source to confirm rights for.
            input_func: Optional custom input function (for testing).
            output_func: Optional custom output function (for testing).

        Returns:
            RightsWorkflowResult with status and next action.
        """
        if input_func is None:
            input_func = input
        if output_func is None:
            output_func = lambda x: print(x, end='')

        # Load source
        source = self.registry.get_by_uuid(source_uuid)
        if source is None:
            return RightsWorkflowResult(
                success=False,
                source=VideoSource(source_uuid=source_uuid, target_account='unknown'),
                action_required='error'
            )

        output_func(f"\n=== Rights Confirmation for {source_uuid} ===\n")

        # Display technical accessibility result
        if source.technical_accessibility:
            output_func(f"Technical accessibility: {source.technical_accessibility.value}\n")

        # Step 1: Rights status
        rights_status = self._confirm_rights_status(source, input_func, output_func)
        if rights_status == RightsStatus.DENIED:
            source.rights_status = rights_status
            source.acquisition_status = AcquisitionStatus.REJECTED
            source.rights_confirmed_by = "interactive"
            source.rights_confirmed_at = datetime.now()
            self.registry.update(source)
            return RightsWorkflowResult(
                success=False,
                source=source,
                action_required='rejected'
            )

        source.rights_status = rights_status

        # Step 2: Download permission
        download_perm = self._confirm_download_permission(source, input_func, output_func)
        source.download_permission = download_perm

        if download_perm == DownloadPermission.NOT_PERMITTED:
            source.acquisition_status = AcquisitionStatus.REJECTED
            source.rights_confirmed_by = "interactive"
            source.rights_confirmed_at = datetime.now()
            self.registry.update(source)
            return RightsWorkflowResult(
                success=False,
                source=source,
                action_required='rejected'
            )
        elif download_perm == DownloadPermission.REQUIRES_MANUAL:
            source.acquisition_status = AcquisitionStatus.AWAITING_MANUAL_UPLOAD
            source.acquisition_method = AcquisitionMethod.MANUAL_UPLOAD
            self.registry.update(source)
            return RightsWorkflowResult(
                success=True,
                source=source,
                action_required='manual_upload'
            )

        # Step 3: Edit permission
        edit_perm = self._confirm_edit_permission(source, input_func, output_func)
        source.edit_permission = edit_perm

        # Step 4: Publish permission
        publish_perm = self._confirm_publish_permission(source, input_func, output_func)
        source.publish_permission = publish_perm

        # Record confirmation
        source.rights_confirmed_by = "interactive"
        source.rights_confirmed_at = datetime.now()

        # Save
        self.registry.update(source)

        # Determine next action
        if download_perm == DownloadPermission.PERMITTED:
            return RightsWorkflowResult(
                success=True,
                source=source,
                action_required='download'
            )

        return RightsWorkflowResult(
            success=True,
            source=source
        )

    def _confirm_rights_status(
        self,
        source: VideoSource,
        input_func: callable,
        output_func: callable
    ) -> RightsStatus:
        """Confirm rights status with the user.

        Args:
            source: The video source.
            input_func: Input function.
            output_func: Output function.

        Returns:
            Confirmed RightsStatus.
        """
        output_func(self.get_confirmation_prompt('rights_status'))

        while True:
            choice = input_func().strip().lower()
            if choice == '1':
                return RightsStatus.USER_CONFIRMED_OWN
            elif choice == '2':
                return RightsStatus.USER_CONFIRMED_LICENSED
            elif choice == '3':
                return RightsStatus.THIRD_PARTY_PUBLIC
            elif choice == '4':
                return RightsStatus.DENIED
            else:
                output_func("Invalid selection. Please choose 1-4: ")

    def _confirm_download_permission(
        self,
        source: VideoSource,
        input_func: callable,
        output_func: callable
    ) -> DownloadPermission:
        """Confirm download permission with the user.

        Args:
            source: The video source.
            input_func: Input function.
            output_func: Output function.

        Returns:
            Confirmed DownloadPermission.
        """
        output_func(self.get_confirmation_prompt('download_permission'))

        while True:
            choice = input_func().strip().lower()
            if choice == '1':
                return DownloadPermission.PERMITTED
            elif choice == '2':
                return DownloadPermission.REQUIRES_MANUAL
            elif choice == '3':
                return DownloadPermission.NOT_PERMITTED
            else:
                output_func("Invalid selection. Please choose 1-3: ")

    def _confirm_edit_permission(
        self,
        source: VideoSource,
        input_func: callable,
        output_func: callable
    ) -> EditPermission:
        """Confirm edit permission with the user.

        Args:
            source: The video source.
            input_func: Input function.
            output_func: Output function.

        Returns:
            Confirmed EditPermission.
        """
        output_func(self.get_confirmation_prompt('edit_permission'))

        while True:
            choice = input_func().strip().lower()
            if choice == '1':
                return EditPermission.PERMITTED
            elif choice == '2':
                return EditPermission.NOT_PERMITTED
            else:
                output_func("Invalid selection. Please choose 1-2: ")

    def _confirm_publish_permission(
        self,
        source: VideoSource,
        input_func: callable,
        output_func: callable
    ) -> PublishPermission:
        """Confirm publish permission with the user.

        Args:
            source: The video source.
            input_func: Input function.
            output_func: Output function.

        Returns:
            Confirmed PublishPermission.
        """
        output_func(self.get_confirmation_prompt('publish_permission'))

        while True:
            choice = input_func().strip().lower()
            if choice == '1':
                return PublishPermission.PERMITTED
            elif choice == '2':
                return PublishPermission.NOT_PERMITTED
            else:
                output_func("Invalid selection. Please choose 1-2: ")

    def can_proceed(
        self,
        source: VideoSource,
        for_step: str = 'download'
    ) -> bool:
        """Check if a source can proceed to a specific step.

        Rights logic:
        - Download permission: required for acquisition
        - Edit permission: required for editing (but not acquisition)
        - Publish permission: required for publishing (but not acquisition/edit)

        Args:
            source: The video source.
            for_step: The step to check ('download', 'edit', 'publish').

        Returns:
            True if the source can proceed to the step.
        """
        if for_step == 'download':
            return source.can_proceed_to_download()
        elif for_step == 'edit':
            return source.can_proceed_to_edit()
        elif for_step == 'publish':
            return source.can_proceed_to_publish()
        else:
            return False

    def get_next_action(self, source: VideoSource) -> Optional[str]:
        """Get the next action for a source based on its permissions.

        Returns:
            Action string: 'manual_upload', 'download', 'edit', 'publish', 'rejected', or None.
        """
        # Check if acquisition is blocked
        if source.acquisition_status == AcquisitionStatus.REJECTED:
            return 'rejected'

        # Download step
        if source.acquisition_status in (
            AcquisitionStatus.PENDING,
            AcquisitionStatus.AWAITING_RIGHTS_CONFIRMATION
        ):
            if source.can_proceed_to_download():
                if source.download_permission == DownloadPermission.REQUIRES_MANUAL:
                    return 'manual_upload'
                return 'download'
            return None

        # Manual upload waiting
        if source.acquisition_status == AcquisitionStatus.AWAITING_MANUAL_UPLOAD:
            if source.requires_manual_upload():
                return 'manual_upload'
            return None

        # Analysis step (no publish permission required)
        if source.acquisition_status == AcquisitionStatus.COMPLETED:
            if source.can_proceed_to_edit():
                return 'edit'
            elif source.can_proceed_to_publish():
                return 'publish'
            return None

        # Edit step
        if source.acquisition_status == AcquisitionStatus.VALIDATING:
            if source.can_proceed_to_edit():
                return 'edit'
            return None

        # Publish step
        if source.acquisition_status == AcquisitionStatus.COMPLETED:
            if source.can_proceed_to_publish():
                return 'publish'
            return None

        return None


def create_rights_manager(config: Config) -> RightsManager:
    """Factory function to create a RightsManager instance.

    Args:
        config: Application configuration.

    Returns:
        RightsManager instance.
    """
    registry = SourceRegistry(config.database.path)
    return RightsManager(registry, config)