#!/usr/bin/env python
"""End-to-end test for creating a 5-second Instagram Reel using the video editor pipeline."""

import os
import sys
import pytest
from pathlib import Path

# Add project root to path
sys.path.insert(0, str(Path(__file__).parent.parent.parent))

from backend.video_editor.editor import VideoEditor, EditorConfig
from backend.video_editor.pipeline import PipelineConfig, EditingPipeline
from backend.video_editor.renderer import RenderPreset
from backend.video_editor.models import EditStyle
from backend.integration.config import IntegrationConfig, QualityCriteria


def _create_test_video(path: Path):
    """Create a test video using FFmpeg lavfi."""
    path.parent.mkdir(parents=True, exist_ok=True)
    import subprocess
    cmd = [
        "ffmpeg", "-y",
        "-f", "lavfi", "-i", "testsrc2=size=1080x1920:rate=30:duration=5",
        "-f", "lavfi", "-i", "sine=frequency=440:duration=5",
        "-c:v", "libx264",
        "-preset", "fast",
        "-crf", "23",
        "-pix_fmt", "yuv420p",
        "-c:a", "aac",
        "-b:a", "128k",
        str(path)
    ]
    result = subprocess.run(cmd, capture_output=True, text=True)
    if result.returncode != 0:
        pytest.skip(f"Could not create test video: {result.stderr}")


@pytest.fixture(scope="class")
def test_video_path():
    """Path to test video - creates if needed."""
    path = Path("media/test_inputs/test_reel_5s.mp4")
    if not path.exists():
        # Try to create it
        _create_test_video(path)
    return str(path)


@pytest.fixture(scope="class")
def editor():
    """Create VideoEditor instance with test config."""
    config = EditorConfig(
        temp_dir="media/tmp",
        output_dir="media/output",
        default_preset=RenderPreset.INSTAGRAM_REEL,
        log_level=10,  # DEBUG
    )
    return VideoEditor(config)


@pytest.fixture(scope="class")
def integration_config():
    """Get integration config in test mode."""
    config = IntegrationConfig(
        test_mode=True,
        auto_approve_in_tests=True,
        enable_human_approval=False,
    )
    config.ensure_directories()
    return config


class TestE2EReel:
    """End-to-end tests for Instagram Reel creation."""

    def test_create_5s_reel_basic(self, editor, test_video_path):
        """Test creating a basic 5-second Instagram Reel."""
        output_path = "media/output/test_reel_basic.mp4"

        result = editor.create_reel(
            video_path=test_video_path,
            style=EditStyle.DEFAULT,
            target_duration=5.0,
            target_resolution=(1080, 1920),
            target_fps=30.0,
            output_path=output_path,
        )

        assert result.success, f"Reel creation failed: {result.error_message}"
        assert os.path.exists(result.output_path), f"Output file not found: {result.output_path}"
        assert result.duration_seconds > 0, "Duration should be positive"
        assert result.file_size_bytes > 0, "File size should be positive"

        # Validate output meets quality criteria
        validation = editor.validate_output(
            result.output_path,
            target_resolution=(1080, 1920),
            target_duration=5.0,
        )

        assert validation is not None, "Validation should return a result"

    @pytest.mark.skip(reason="whisper module not installed - requires additional dependencies")
    def test_create_5s_reel_with_captions(self, editor, test_video_path):
        """Test creating a 5-second Reel with auto-generated captions."""
        output_path = "media/output/test_reel_captions.mp4"

        result = editor.create_reel(
            video_path=test_video_path,
            style=EditStyle.DEFAULT,
            target_duration=5.0,
            target_resolution=(1080, 1920),
            target_fps=30.0,
            add_captions=True,
            output_path=output_path,
        )

        assert result.success, f"Reel creation failed: {result.error_message}"
        assert os.path.exists(result.output_path), f"Output file not found: {result.output_path}"

    def test_create_5s_reel_with_background_music(self, editor, test_video_path):
        """Test creating a 5-second Reel with background music."""
        # Create a simple background music track
        music_path = "media/test_inputs/bg_music.mp3"
        if not os.path.exists(music_path):
            import subprocess
            Path(music_path).parent.mkdir(parents=True, exist_ok=True)
            cmd = [
                "ffmpeg", "-y",
                "-f", "lavfi", "-i", "sine=frequency=220:duration=5",
                "-c:a", "libmp3lame",
                "-b:a", "128k",
                music_path
            ]
            subprocess.run(cmd, capture_output=True)

        output_path = "media/output/test_reel_music.mp4"

        result = editor.create_reel(
            video_path=test_video_path,
            style=EditStyle.VIBRANT,
            target_duration=5.0,
            target_resolution=(1080, 1920),
            target_fps=30.0,
            background_music=music_path if os.path.exists(music_path) else None,
            music_volume=0.3,
            output_path=output_path,
        )

        assert result.success, f"Reel creation failed: {result.error_message}"
        assert os.path.exists(result.output_path), f"Output file not found: {result.output_path}"

    def test_create_5s_reel_with_transitions(self, editor, test_video_path):
        """Test creating a 5-second Reel with transitions and effects."""
        output_path = "media/output/test_reel_effects.mp4"

        result = editor.create_reel(
            video_path=test_video_path,
            style=EditStyle.HIGH_ENERGY,
            target_duration=5.0,
            target_resolution=(1080, 1920),
            target_fps=30.0,
            add_captions=False,
            output_path=output_path,
        )

        assert result.success, f"Reel creation failed: {result.error_message}"
        assert os.path.exists(result.output_path), f"Output file not found: {result.output_path}"

    def test_pipeline_direct_execution(self, test_video_path, integration_config):
        """Test executing the EditingPipeline directly with full configuration."""
        from backend.video_editor.models import EditingPlan, EditOperation, OperationType, ColorGrade

        pipeline_config = PipelineConfig(
            enable_scene_detection=False,
            enable_clip_selection=False,
            target_resolution=(1080, 1920),
            target_fps=30,
        )

        pipeline = EditingPipeline(
            ffmpeg_path="ffmpeg",
            ffprobe_path="ffprobe",
            config=pipeline_config,
        )

        # Build a comprehensive editing plan
        plan = EditingPlan(
            video_path=test_video_path,
            source_video=test_video_path,
            target_aspect_ratio=(9, 16),
            target_duration=5.0,
            target_fps=30.0,
            style=EditStyle.CINEMATIC,
            operations=[
                EditOperation(
                    type=OperationType.RESIZE,
                    timestamp=0.0,
                    duration=5.0,
                    parameters={
                        "target_resolution": (1080, 1920),
                        "target_fps": 30.0,
                        "preserve_content": True,
                    }
                ),
                EditOperation(
                    type=OperationType.COLOR_GRADE,
                    timestamp=0.0,
                    duration=5.0,
                    parameters=ColorGrade(
                        brightness=0.05,
                        contrast=0.1,
                        saturation=1.1,
                        warmth=0.1,
                    ).model_dump()
                ),
            ],
            clips=[],
            color_grade=None,
            background_music=None,
            sound_effects=[],
            subtitles=[],
            intro=None,
            outro=None,
            watermark=None,
        )

        output_path = "media/output/test_pipeline_direct.mp4"
        result = pipeline.execute(plan, output_path)

        assert result.success, f"Pipeline execution failed: {result.error_message}"
        assert os.path.exists(output_path), f"Output file not found: {output_path}"

    def test_render_preset_validation(self, editor, test_video_path):
        """Test rendering with different presets and validation."""
        presets_to_test = [
            RenderPreset.INSTAGRAM_REEL,
            RenderPreset.INSTAGRAM_STORY,
            RenderPreset.INSTAGRAM_FEED,
        ]

        for preset in presets_to_test:
            output_path = f"media/output/test_preset_{preset.value}.mp4"

            result = editor.render(
                video_path=test_video_path,
                output_path=output_path,
                preset=preset,
            )

            assert result.success, f"Render with {preset.value} failed: {result.error_message}"
            assert os.path.exists(output_path), f"Output file not found: {output_path}"

    def test_quality_criteria_validation(self, editor, test_video_path, integration_config):
        """Test that output meets Instagram Reel quality criteria."""
        output_path = "media/output/test_quality.mp4"

        result = editor.create_reel(
            video_path=test_video_path,
            style=EditStyle.DEFAULT,
            target_duration=5.0,
            target_resolution=(1080, 1920),
            target_fps=30.0,
            output_path=output_path,
        )

        assert result.success, f"Reel creation failed: {result.error_message}"

        # Validate against quality criteria from IntegrationConfig
        validation = editor.validate_output(
            result.output_path,
            target_resolution=(1080, 1920),
            target_duration=5.0,
        )

        # Check that validation ran
        assert validation is not None, "Validation should return a result"

        # Verify key quality criteria
        assert validation.width == 1080, f"Width should be 1080, got {validation.width}"
        assert validation.height == 1920, f"Height should be 1920, got {validation.height}"
        assert validation.duration > 0, "Duration should be positive"
        assert abs(validation.duration - 5.0) < 1.0, f"Duration should be ~5s, got {validation.duration}"
        assert validation.fps >= 24, f"FPS should be >= 24, got {validation.fps}"

        # Aspect ratio check (9:16 = 0.5625)
        aspect_ratio = validation.width / validation.height
        expected_ratio = 9 / 16
        assert abs(aspect_ratio - expected_ratio) < 0.05, \
            f"Aspect ratio should be ~9:16, got {aspect_ratio:.4f}"

    def test_batch_processing(self, editor, test_video_path):
        """Test batch processing multiple videos."""
        video_paths = [test_video_path, test_video_path]  # Use same video twice

        results = editor.process_batch(
            video_paths=video_paths,
            style=EditStyle.DEFAULT,
            target_duration=5.0,
            output_dir="media/output/batch",
        )

        assert len(results) == 2, "Should have 2 results"
        for i, result in enumerate(results):
            assert result.success, f"Batch item {i} failed: {result.error_message}"
            assert os.path.exists(result.output_path), f"Batch item {i} output not found"

    def test_editor_component_access(self, editor, test_video_path):
        """Test accessing individual editor components."""
        # Test analyzer
        analysis = editor.analyze(test_video_path)
        assert analysis.duration_seconds > 0
        assert analysis.width == 1080
        assert analysis.height == 1920

        # Test scene detector
        scenes = editor.detect_scenes(test_video_path)
        assert isinstance(scenes, list)

        # Test clip selector
        clips = editor.select_best_clips(test_video_path, target_duration=5.0)
        assert isinstance(clips, list)

        # Test transform
        transformed = editor.transform_video(
            test_video_path,
            target_resolution=(1080, 1920),
            target_fps=30.0,
        )
        assert os.path.exists(transformed)

        # Test color grading
        from backend.video_editor.models import ColorGrade
        grade = ColorGrade(brightness=0.1, contrast=0.1, saturation=1.2)
        graded = editor.apply_color_grade(test_video_path, grade)
        assert os.path.exists(graded)

        # Test thumbnail generation
        thumb = editor.generate_thumbnail(test_video_path, timestamp=1.0)
        assert os.path.exists(thumb)

        # Test video info
        info = editor.get_video_info(test_video_path)
        assert info["duration"] > 0
        assert info["width"] == 1080
        assert info["height"] == 1920


if __name__ == "__main__":
    pytest.main([__file__, "-v", "--tb=short"])