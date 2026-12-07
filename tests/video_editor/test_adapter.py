"""Tests for VideoEditorAdapter."""

import pytest
from pathlib import Path
from unittest.mock import Mock, MagicMock, patch, PropertyMock
from pydantic import ValidationError

from backend.video_editor.adapter import VideoEditorAdapter, get_adapter, set_adapter
from backend.source_manager.editor_interface import (
    EditorInput,
    EditorOutput,
    VideoMetadata,
    VideoAnalysis,
    AudioAnalysis,
    VideoCodec,
    AudioCodec,
)
from backend.video_editor.models import (
    EditResult,
    EditStyle,
    OperationType,
    ColorGrade,
)
from backend.video_editor.renderer import RenderPreset


class TestVideoEditorAdapter:
    """Tests for VideoEditorAdapter class."""

    def test_adapter_initialization(self):
        """Test adapter initializes correctly."""
        adapter = VideoEditorAdapter()
        assert adapter is not None
        assert adapter.editor is not None
        assert adapter.renderer is not None

    def test_adapter_initialization_with_config(self):
        """Test adapter initialization with custom config."""
        from backend.video_editor.editor import EditorConfig
        config = EditorConfig(temp_dir="custom/tmp", output_dir="custom/output")
        adapter = VideoEditorAdapter(config=config)
        assert adapter.editor.config.temp_dir == "custom/tmp"
        assert adapter.editor.config.output_dir == "custom/output"

    def test_get_supported_formats(self):
        """Test getting supported input formats."""
        adapter = VideoEditorAdapter()
        formats = adapter.get_supported_formats()

        assert isinstance(formats, list)
        assert len(formats) > 0
        assert 'mp4' in formats
        assert 'mov' in formats
        assert 'mkv' in formats

    def test_get_supported_codecs(self):
        """Test getting supported codecs."""
        adapter = VideoEditorAdapter()
        codecs = adapter.get_supported_codecs()

        assert isinstance(codecs, dict)
        assert 'video' in codecs
        assert 'audio' in codecs
        assert isinstance(codecs['video'], list)
        assert isinstance(codecs['audio'], list)
        assert 'h264' in codecs['video']
        assert 'aac' in codecs['audio']

    def test_validate_input_valid(self, tmp_path):
        """Test validate_input with valid input."""
        adapter = VideoEditorAdapter()

        # Create a mock video file
        video_file = tmp_path / "test.mp4"
        video_file.write_bytes(b"fake video content")

        # Create valid EditorInput
        input_data = EditorInput(
            source_uuid="test-uuid-123",
            local_path=video_file,
            metadata=VideoMetadata(
                duration_seconds=30.0,
                video=VideoAnalysis(
                    codec=VideoCodec.H264,
                    width=1920,
                    height=1080,
                    fps=30.0,
                ),
                audio=AudioAnalysis(
                    codec=AudioCodec.AAC,
                    channels=2,
                    sample_rate=44100,
                ),
                file_size_bytes=1000000,
                container="mp4",
            ),
            target_account="test_account",
            edit_instructions={},
        )

        assert adapter.validate_input(input_data) is True

    def test_validate_input_file_not_exists(self):
        """Test validate_input with non-existent file."""
        adapter = VideoEditorAdapter()

        input_data = EditorInput(
            source_uuid="test-uuid-123",
            local_path=Path("/nonexistent/file.mp4"),
            metadata=VideoMetadata(
                duration_seconds=30.0,
                video=VideoAnalysis(
                    codec=VideoCodec.H264,
                    width=1920,
                    height=1080,
                    fps=30.0,
                ),
                file_size_bytes=1000000,
                container="mp4",
            ),
            target_account="test_account",
        )

        assert adapter.validate_input(input_data) is False

    def test_validate_input_unsupported_format(self, tmp_path):
        """Test validate_input with unsupported format."""
        adapter = VideoEditorAdapter()

        video_file = tmp_path / "test.xyz"
        video_file.write_bytes(b"fake content")

        input_data = EditorInput(
            source_uuid="test-uuid-123",
            local_path=video_file,
            metadata=VideoMetadata(
                duration_seconds=30.0,
                video=VideoAnalysis(
                    codec=VideoCodec.H264,
                    width=1920,
                    height=1080,
                    fps=30.0,
                ),
                file_size_bytes=1000000,
                container="xyz",
            ),
            target_account="test_account",
        )

        assert adapter.validate_input(input_data) is False

    def test_validate_input_unsupported_video_codec(self, tmp_path):
        """Test validate_input with unsupported video codec (prores not in adapter)."""
        adapter = VideoEditorAdapter()

        video_file = tmp_path / "test.mp4"
        video_file.write_bytes(b"fake content")

        # Use PRORES which is a valid VideoCodec enum value but not in adapter's SUPPORTED_CODECS
        input_data = EditorInput(
            source_uuid="test-uuid-123",
            local_path=video_file,
            metadata=VideoMetadata(
                duration_seconds=30.0,
                video=VideoAnalysis(
                    codec=VideoCodec.PRORES,  # Valid enum but not in adapter's supported list
                    width=1920,
                    height=1080,
                    fps=30.0,
                ),
                file_size_bytes=1000000,
                container="mp4",
            ),
            target_account="test_account",
        )

        assert adapter.validate_input(input_data) is False

    def test_validate_input_unsupported_audio_codec(self, tmp_path):
        """Test validate_input with unsupported audio codec (pcm not in adapter)."""
        adapter = VideoEditorAdapter()

        video_file = tmp_path / "test.mp4"
        video_file.write_bytes(b"fake content")

        # Use PCM which is a valid AudioCodec enum value but not in adapter's SUPPORTED_CODECS
        input_data = EditorInput(
            source_uuid="test-uuid-123",
            local_path=video_file,
            metadata=VideoMetadata(
                duration_seconds=30.0,
                video=VideoAnalysis(
                    codec=VideoCodec.H264,
                    width=1920,
                    height=1080,
                    fps=30.0,
                ),
                audio=AudioAnalysis(
                    codec=AudioCodec.PCM,  # Valid enum but not in adapter's supported list
                    channels=2,
                    sample_rate=44100,
                ),
                file_size_bytes=1000000,
                container="mp4",
            ),
            target_account="test_account",
        )

        assert adapter.validate_input(input_data) is False

    def test_validate_input_empty_target_account(self, tmp_path):
        """Test validate_input with empty target account."""
        adapter = VideoEditorAdapter()

        video_file = tmp_path / "test.mp4"
        video_file.write_bytes(b"fake content")

        input_data = EditorInput(
            source_uuid="test-uuid-123",
            local_path=video_file,
            metadata=VideoMetadata(
                duration_seconds=30.0,
                video=VideoAnalysis(
                    codec=VideoCodec.H264,
                    width=1920,
                    height=1080,
                    fps=30.0,
                ),
                file_size_bytes=1000000,
                container="mp4",
            ),
            target_account="",
        )

        assert adapter.validate_input(input_data) is False

    def test_validate_input_path_not_file(self, tmp_path):
        """Test validate_input with path that is not a file."""
        adapter = VideoEditorAdapter()

        input_data = EditorInput(
            source_uuid="test-uuid-123",
            local_path=tmp_path,  # This is a directory, not a file
            metadata=VideoMetadata(
                duration_seconds=30.0,
                video=VideoAnalysis(
                    codec=VideoCodec.H264,
                    width=1920,
                    height=1080,
                    fps=30.0,
                ),
                file_size_bytes=1000000,
                container="mp4",
            ),
            target_account="test_account",
        )

        assert adapter.validate_input(input_data) is False

    @patch('backend.video_editor.adapter.VideoEditor.edit_with_plan')
    def test_submit_success(self, mock_edit_with_plan, tmp_path):
        """Test successful submit delegation."""
        adapter = VideoEditorAdapter()

        video_file = tmp_path / "test.mp4"
        video_file.write_bytes(b"fake content")

        input_data = EditorInput(
            source_uuid="test-uuid-123",
            local_path=video_file,
            metadata=VideoMetadata(
                duration_seconds=30.0,
                video=VideoAnalysis(
                    codec=VideoCodec.H264,
                    width=1920,
                    height=1080,
                    fps=30.0,
                ),
                file_size_bytes=1000000,
                container="mp4",
            ),
            target_account="test_account",
        )

        # Mock the edit_with_plan result
        mock_result = EditResult(
            success=True,
            output_path=str(tmp_path / "output.mp4"),
            duration_seconds=30.0,
            file_size_bytes=500000,
        )
        mock_edit_with_plan.return_value = mock_result

        # Create output file for validation
        output_file = tmp_path / "output.mp4"
        output_file.write_bytes(b"output content")

        output = adapter.submit(input_data)

        assert output.success is True
        assert output.duration_seconds == 30.0
        assert output.file_size_bytes == 500000
        assert isinstance(output.processed_path, Path)
        mock_edit_with_plan.assert_called_once()

    @patch('backend.video_editor.adapter.VideoEditor.edit_with_plan')
    def test_submit_failure(self, mock_edit_with_plan, tmp_path):
        """Test submit with editing failure."""
        adapter = VideoEditorAdapter()

        video_file = tmp_path / "test.mp4"
        video_file.write_bytes(b"fake content")

        input_data = EditorInput(
            source_uuid="test-uuid-123",
            local_path=video_file,
            metadata=VideoMetadata(
                duration_seconds=30.0,
                video=VideoAnalysis(
                    codec=VideoCodec.H264,
                    width=1920,
                    height=1080,
                    fps=30.0,
                ),
                file_size_bytes=1000000,
                container="mp4",
            ),
            target_account="test_account",
        )

        # Mock the edit_with_plan to raise an exception
        mock_edit_with_plan.side_effect = Exception("Editing failed")

        output = adapter.submit(input_data)

        assert output.success is False
        assert "Editing failed" in output.render_log
        assert output.duration_seconds == 0.0
        assert output.file_size_bytes == 0
        assert len(output.warnings) > 0

    @patch('backend.video_editor.adapter.VideoEditor.edit_with_plan')
    def test_submit_invalid_input_raises(self, mock_edit_with_plan, tmp_path):
        """Test submit raises ValueError for invalid input."""
        adapter = VideoEditorAdapter()

        # Create file with unsupported extension
        video_file = tmp_path / "test.xyz"
        video_file.write_bytes(b"fake content")

        input_data = EditorInput(
            source_uuid="test-uuid-123",
            local_path=video_file,
            metadata=VideoMetadata(
                duration_seconds=30.0,
                video=VideoAnalysis(
                    codec=VideoCodec.H264,
                    width=1920,
                    height=1080,
                    fps=30.0,
                ),
                file_size_bytes=1000000,
                container="xyz",
            ),
            target_account="test_account",
        )

        with pytest.raises(ValueError, match="Invalid editor input"):
            adapter.submit(input_data)

        mock_edit_with_plan.assert_not_called()

    def test_build_editing_plan(self, tmp_path):
        """Test building editing plan from EditorInput."""
        adapter = VideoEditorAdapter()

        video_file = tmp_path / "test.mp4"
        video_file.write_bytes(b"fake content")

        input_data = EditorInput(
            source_uuid="test-uuid-123",
            local_path=video_file,
            metadata=VideoMetadata(
                duration_seconds=60.0,
                video=VideoAnalysis(
                    codec=VideoCodec.H264,
                    width=1920,
                    height=1080,
                    fps=30.0,
                ),
                file_size_bytes=1000000,
                container="mp4",
            ),
            target_account="test_account",
            edit_instructions={
                'style': 'cinematic',
                'preset': 'instagram_reel',
                'background_music': 'music.mp3',
                'music_volume': 0.5,
                'color_grade': {'brightness': 0.1, 'contrast': 0.2},
            },
        )

        plan = adapter._build_editing_plan(input_data)

        assert plan is not None
        assert plan.source_video == str(video_file)
        assert plan.target_duration == 30.0  # min(30, 60)
        assert plan.style == EditStyle.CINEMATIC
        assert len(plan.operations) > 0
        assert plan.color_grade is not None
        assert plan.background_music is not None
        assert plan.background_music.path == 'music.mp3'
        assert plan.background_music.volume == 0.5

    def test_build_editing_plan_defaults(self, tmp_path):
        """Test building editing plan with minimal instructions."""
        adapter = VideoEditorAdapter()

        video_file = tmp_path / "test.mp4"
        video_file.write_bytes(b"fake content")

        input_data = EditorInput(
            source_uuid="test-uuid-123",
            local_path=video_file,
            metadata=VideoMetadata(
                duration_seconds=60.0,
                video=VideoAnalysis(
                    codec=VideoCodec.H264,
                    width=1920,
                    height=1080,
                    fps=30.0,
                ),
                file_size_bytes=1000000,
                container="mp4",
            ),
            target_account="test_account",
            edit_instructions={},
        )

        plan = adapter._build_editing_plan(input_data)

        assert plan is not None
        assert plan.style == EditStyle.DEFAULT
        assert len(plan.operations) > 0
        assert plan.color_grade is not None

    def test_generate_output_path(self, tmp_path):
        """Test output path generation."""
        adapter = VideoEditorAdapter()

        path = adapter._generate_output_path("test-uuid-123")

        assert "edited_test-uuid-123_" in path
        assert path.endswith(".mp4")
        assert str(tmp_path) not in path  # Should use editor's output dir

    def test_convert_result(self):
        """Test converting EditResult to EditorOutput."""
        adapter = VideoEditorAdapter()

        result = EditResult(
            success=True,
            output_path="/path/to/output.mp4",
            duration_seconds=25.5,
            file_size_bytes=2000000,
            warnings=["Minor warning"],
        )

        output = adapter._convert_result(result)

        assert isinstance(output, EditorOutput)
        assert output.success is True
        assert output.processed_path == Path("/path/to/output.mp4")
        assert output.duration_seconds == 25.5
        assert output.file_size_bytes == 2000000
        assert output.warnings == ["Minor warning"]
        assert output.render_log == ""

    def test_convert_result_none_path(self):
        """Test converting EditResult with no output path."""
        adapter = VideoEditorAdapter()

        result = EditResult(
            success=False,
            output_path=None,
            error_message="Failed",
        )

        output = adapter._convert_result(result)

        assert output.success is False
        assert output.processed_path == Path("")

    def test_validate_input_unknown_codec_string(self, tmp_path):
        """Test validate_input handles unknown codec strings."""
        adapter = VideoEditorAdapter()

        video_file = tmp_path / "test.mp4"
        video_file.write_bytes(b"fake content")

        input_data = EditorInput(
            source_uuid="test-uuid-123",
            local_path=video_file,
            metadata=VideoMetadata(
                duration_seconds=30.0,
                video=VideoAnalysis(
                    codec="unknown",  # String instead of enum
                    width=1920,
                    height=1080,
                    fps=30.0,
                ),
                file_size_bytes=1000000,
                container="mp4",
            ),
            target_account="test_account",
        )

        # Should pass validation since "unknown" is allowed
        assert adapter.validate_input(input_data) is True


class TestAdapterGlobalFunctions:
    """Tests for global adapter functions."""

    def test_get_adapter_creates_instance(self):
        """Test get_adapter creates instance on first call."""
        set_adapter(None)  # Reset
        adapter = get_adapter()
        assert adapter is not None
        assert isinstance(adapter, VideoEditorAdapter)

    def test_get_adapter_returns_same_instance(self):
        """Test get_adapter returns same instance on subsequent calls."""
        set_adapter(None)  # Reset
        adapter1 = get_adapter()
        adapter2 = get_adapter()
        assert adapter1 is adapter2

    def test_set_adapter(self):
        """Test set_adapter replaces global instance."""
        custom_adapter = VideoEditorAdapter()
        set_adapter(custom_adapter)
        assert get_adapter() is custom_adapter


class TestAdapterProtocolCompliance:
    """Tests ensuring adapter complies with VideoEditor Protocol."""

    def test_has_submit_method(self):
        """Test adapter has submit method."""
        adapter = VideoEditorAdapter()
        assert hasattr(adapter, 'submit')
        assert callable(adapter.submit)

    def test_has_validate_input_method(self):
        """Test adapter has validate_input method."""
        adapter = VideoEditorAdapter()
        assert hasattr(adapter, 'validate_input')
        assert callable(adapter.validate_input)

    def test_has_get_supported_formats_method(self):
        """Test adapter has get_supported_formats method."""
        adapter = VideoEditorAdapter()
        assert hasattr(adapter, 'get_supported_formats')
        assert callable(adapter.get_supported_formats)

    def test_has_get_supported_codecs_method(self):
        """Test adapter has get_supported_codecs method."""
        adapter = VideoEditorAdapter()
        assert hasattr(adapter, 'get_supported_codecs')
        assert callable(adapter.get_supported_codecs)

    def test_submit_signature(self):
        """Test submit method signature matches protocol."""
        import inspect
        adapter = VideoEditorAdapter()
        sig = inspect.signature(adapter.submit)
        params = list(sig.parameters.keys())
        assert 'input' in params

    def test_validate_input_signature(self):
        """Test validate_input method signature matches protocol."""
        import inspect
        adapter = VideoEditorAdapter()
        sig = inspect.signature(adapter.validate_input)
        params = list(sig.parameters.keys())
        assert 'input' in params


class TestAdapterInputPreservation:
    """Tests that adapter preserves input properties correctly."""

    def test_preserves_source_uuid(self, tmp_path):
        """Test that source_uuid is preserved through the pipeline."""
        adapter = VideoEditorAdapter()

        video_file = tmp_path / "test.mp4"
        video_file.write_bytes(b"fake content")

        input_data = EditorInput(
            source_uuid="preserve-this-uuid",
            local_path=video_file,
            metadata=VideoMetadata(
                duration_seconds=30.0,
                video=VideoAnalysis(
                    codec=VideoCodec.H264,
                    width=1920,
                    height=1080,
                    fps=30.0,
                ),
                file_size_bytes=1000000,
                container="mp4",
            ),
            target_account="test_account",
        )

        with patch.object(adapter.editor, 'edit_with_plan') as mock_edit:
            mock_edit.return_value = EditResult(
                success=True,
                output_path=str(tmp_path / "out.mp4"),
                duration_seconds=30.0,
            )
            (tmp_path / "out.mp4").write_bytes(b"out")

            output = adapter.submit(input_data)

        # Verify the plan was built with correct source
        call_args = mock_edit.call_args
        plan = call_args[0][0]
        assert plan.source_video == str(video_file)

    def test_preserves_edit_instructions(self, tmp_path):
        """Test that edit_instructions are translated to plan."""
        adapter = VideoEditorAdapter()

        video_file = tmp_path / "test.mp4"
        video_file.write_bytes(b"fake content")

        input_data = EditorInput(
            source_uuid="test-uuid",
            local_path=video_file,
            metadata=VideoMetadata(
                duration_seconds=30.0,
                video=VideoAnalysis(
                    codec=VideoCodec.H264,
                    width=1920,
                    height=1080,
                    fps=30.0,
                ),
                file_size_bytes=1000000,
                container="mp4",
            ),
            target_account="test_account",
            edit_instructions={
                'style': 'vibrant',
                'preset': 'tiktok',
                'intro_path': 'intro.mp4',
                'outro_path': 'outro.mp4',
                'watermark_path': 'logo.png',
            },
        )

        with patch.object(adapter.editor, 'edit_with_plan') as mock_edit:
            mock_edit.return_value = EditResult(
                success=True,
                output_path=str(tmp_path / "out.mp4"),
                duration_seconds=30.0,
            )
            (tmp_path / "out.mp4").write_bytes(b"out")

            output = adapter.submit(input_data)

        call_args = mock_edit.call_args
        plan = call_args[0][0]
        assert plan.style == EditStyle.VIBRANT
        assert plan.intro == 'intro.mp4'
        assert plan.outro == 'outro.mp4'
        assert plan.watermark == 'logo.png'


class TestAdapterFailureHandling:
    """Tests for adapter failure handling."""

    def test_submit_handles_edit_exception(self, tmp_path):
        """Test submit handles exceptions from editor."""
        adapter = VideoEditorAdapter()

        video_file = tmp_path / "test.mp4"
        video_file.write_bytes(b"fake content")

        input_data = EditorInput(
            source_uuid="test-uuid",
            local_path=video_file,
            metadata=VideoMetadata(
                duration_seconds=30.0,
                video=VideoAnalysis(
                    codec=VideoCodec.H264,
                    width=1920,
                    height=1080,
                    fps=30.0,
                ),
                file_size_bytes=1000000,
                container="mp4",
            ),
            target_account="test_account",
        )

        with patch.object(adapter.editor, 'edit_with_plan', side_effect=RuntimeError("FFmpeg error")):
            output = adapter.submit(input_data)

        assert output.success is False
        assert "FFmpeg error" in output.render_log
        assert output.duration_seconds == 0.0

    def test_submit_returns_editor_output_on_failure(self, tmp_path):
        """Test submit returns proper EditorOutput on failure."""
        adapter = VideoEditorAdapter()

        video_file = tmp_path / "test.mp4"
        video_file.write_bytes(b"fake content")

        input_data = EditorInput(
            source_uuid="test-uuid",
            local_path=video_file,
            metadata=VideoMetadata(
                duration_seconds=30.0,
                video=VideoAnalysis(
                    codec=VideoCodec.H264,
                    width=1920,
                    height=1080,
                    fps=30.0,
                ),
                file_size_bytes=1000000,
                container="mp4",
            ),
            target_account="test_account",
        )

        with patch.object(adapter.editor, 'edit_with_plan', side_effect=ValueError("Invalid plan")):
            output = adapter.submit(input_data)

        assert isinstance(output, EditorOutput)
        assert output.success is False
        assert len(output.warnings) > 0
        assert output.file_size_bytes == 0


class TestAdapterOutputValidation:
    """Tests for adapter output validation."""

    def test_output_has_required_fields(self, tmp_path):
        """Test output has all required EditorOutput fields."""
        adapter = VideoEditorAdapter()

        video_file = tmp_path / "test.mp4"
        video_file.write_bytes(b"fake content")

        input_data = EditorInput(
            source_uuid="test-uuid",
            local_path=video_file,
            metadata=VideoMetadata(
                duration_seconds=30.0,
                video=VideoAnalysis(
                    codec=VideoCodec.H264,
                    width=1920,
                    height=1080,
                    fps=30.0,
                ),
                file_size_bytes=1000000,
                container="mp4",
            ),
            target_account="test_account",
        )

        with patch.object(adapter.editor, 'edit_with_plan') as mock_edit:
            mock_edit.return_value = EditResult(
                success=True,
                output_path=str(tmp_path / "out.mp4"),
                duration_seconds=30.0,
                file_size_bytes=100000,
                warnings=["Warning 1", "Warning 2"],
            )
            (tmp_path / "out.mp4").write_bytes(b"out")

            output = adapter.submit(input_data)

        assert hasattr(output, 'processed_path')
        assert hasattr(output, 'render_log')
        assert hasattr(output, 'success')
        assert hasattr(output, 'warnings')
        assert hasattr(output, 'duration_seconds')
        assert hasattr(output, 'file_size_bytes')

    def test_output_types_correct(self, tmp_path):
        """Test output field types are correct."""
        adapter = VideoEditorAdapter()

        video_file = tmp_path / "test.mp4"
        video_file.write_bytes(b"fake content")

        input_data = EditorInput(
            source_uuid="test-uuid",
            local_path=video_file,
            metadata=VideoMetadata(
                duration_seconds=30.0,
                video=VideoAnalysis(
                    codec=VideoCodec.H264,
                    width=1920,
                    height=1080,
                    fps=30.0,
                ),
                file_size_bytes=1000000,
                container="mp4",
            ),
            target_account="test_account",
        )

        with patch.object(adapter.editor, 'edit_with_plan') as mock_edit:
            mock_edit.return_value = EditResult(
                success=True,
                output_path=str(tmp_path / "out.mp4"),
                duration_seconds=30.0,
                file_size_bytes=100000,
            )
            (tmp_path / "out.mp4").write_bytes(b"out")

            output = adapter.submit(input_data)

        assert isinstance(output.processed_path, Path)
        assert isinstance(output.render_log, str)
        assert isinstance(output.success, bool)
        assert isinstance(output.warnings, list)
        assert isinstance(output.duration_seconds, float)
        assert isinstance(output.file_size_bytes, int)


if __name__ == "__main__":
    pytest.main([__file__, "-v"])