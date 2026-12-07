"""Intelligent clip selection module.

This module provides intelligent clip selection based on:
- Scene analysis
- Motion activity
- Visual energy
- Duration constraints
"""

import random
from typing import List, Optional
from dataclasses import dataclass

from .models import Scene, Clip, EditStyle
from .config import ClipSelectionConfig


class ClipSelector:
    """Selects optimal clips from scenes for editing.

    Uses multiple scoring factors to determine which
    scenes/clips to include in the final edit.
    """

    def __init__(self, config: Optional[ClipSelectionConfig] = None):
        """Initialize the clip selector.

        Args:
            config: Clip selection configuration.
        """
        from .config import FFmpegConfig
        self.config = config or ClipSelectionConfig()

    def select_clips(self, scenes: List[Scene],
                     target_style: EditStyle = EditStyle.DEFAULT,
                     preferred_duration: Optional[float] = None) -> List[Clip]:
        """Select clips from scenes based on scoring criteria.

        Args:
            scenes: List of detected scenes.
            target_style: Target edit style for scoring.
            preferred_duration: Target duration for final output.

        Returns:
            List of selected clips.
        """
        if not scenes:
            return []

        # Score each scene
        scored_scenes = []
        for scene in scenes:
            score = self._score_scene(scene, target_style)
            scored_scenes.append((scene, score))

        # Sort by score (descending)
        scored_scenes.sort(key=lambda x: x[1], reverse=True)

        # Select top clips based on style and duration
        clips = []
        total_duration = 0.0
        max_duration = preferred_duration or 60.0  # Default max

        for scene, score in scored_scenes:
            if total_duration >= max_duration:
                break

            clip = self._create_clip_from_scene(scene, score)
            if clip and clip.duration >= self.config.min_clip_duration:
                # Check if adding this clip would exceed max duration
                if total_duration + clip.duration <= max_duration + self.config.max_clip_duration:
                    clips.append(clip)
                    total_duration += clip.duration

        # If we need more clips, add from remaining scenes
        if len(clips) < self.config.target_clip_count:
            for scene, score in scored_scenes[len(clips):]:
                clip = self._create_clip_from_scene(scene, score)
                if clip and clip.duration >= self.config.min_clip_duration:
                    clips.append(clip)
                    if len(clips) >= self.config.target_clip_count:
                        break

        return clips

    def _score_scene(self, scene: Scene, style: EditStyle) -> float:
        """Score a scene for inclusion based on multiple factors.

        Scoring factors:
        - Visual energy (match to style)
        - Motion amount
        - Duration suitability
        - Confidence
        """
        score = 0.0

        # Duration score (prefer 3-8 seconds)
        duration_score = self._duration_score(scene.duration)
        score += duration_score * self.config.duration_weight

        # Energy score (relative to style preference)
        energy_score = self._energy_score(scene.visual_energy, style)
        score += energy_score * self.config.energy_weight

        # Motion score
        motion_score = self._motion_score(scene.motion_amount)
        score += motion_score * self.config.motion_weight

        # Color diversity score
        color_score = 0.5  # Default
        if scene.dominant_color:
            # Prefer scenes with some color variation
            color_score = 0.5 + (0.5 if scene.color_temperature != "unknown" else -0.2)
        score += color_score * self.config.color_weight

        # Confidence bonus
        score += scene.confidence * 0.2

        return score

    def _duration_score(self, duration: float) -> float:
        """Score based on duration suitability.

        Prefers clips in the 2-8 second range.
        """
        min_d = self.config.min_clip_duration
        max_d = self.config.max_clip_duration

        if duration < min_d:
            return 0.0  # Too short

        if duration <= (min_d + max_d) / 2:
            # Linear increase from min to average
            return (duration - min_d) / ((min_d + max_d) / 2 - min_d)
        else:
            # Linear decrease from average to max
            return 1.0 - (duration - (min_d + max_d) / 2) / (max_d - (min_d + max_d) / 2)

    def _energy_score(self, energy: float, style: EditStyle) -> float:
        """Score based on visual energy matching style.

        Different styles prefer different energy levels:
        - HIGH_ENERGY, VIBRANT: high energy
        - CINEMATIC, MOODY: low-medium energy
        - MINIMAL, CLEAN: low energy
        """
        style_preferences = {
            EditStyle.DEFAULT: 0.5,
            EditStyle.CINEMATIC: 0.3,
            EditStyle.VIBRANT: 0.7,
            EditStyle.MINIMAL: 0.2,
            EditStyle.HIGH_ENERGY: 0.8,
            EditStyle.MUSIC_SYNC: 0.6,
            EditStyle.CLEAN: 0.4,
            EditStyle.VINTAGE: 0.4,
            EditStyle.MOODY: 0.2,
            EditStyle.BRIGHT: 0.7,
        }

        preferred_energy = style_preferences.get(style, 0.5)

        # Score based on distance from preferred
        if energy >= preferred_energy:
            return 1.0
        else:
            return 0.5 + 0.5 * (energy / preferred_energy)

    def _motion_score(self, motion: float) -> float:
        """Score based on motion amount.

        High motion is generally more engaging for short-form content,
        unless it exceeds exclusion threshold.
        """
        if motion > self.config.motion_exclusion_threshold:
            if self.config.exclude_high_motion:
                return 0.0
            else:
                # Partial penalty
                return max(0.1, 1.0 - (motion - self.config.motion_exclusion_threshold))

        return motion + 0.5  # Base score of 0.5 for normal motion

    def _create_clip_from_scene(self, scene: Scene, score: float) -> Optional[Clip]:
        """Create a Clip object from a Scene.

        May trim the scene to optimal within-scene moment.
        """
        # For now, use the whole scene
        # Could be enhanced to find peak moments within scene

        duration = scene.end_time - scene.start_time

        # Apply duration constraints
        if duration > self.config.max_clip_duration:
            # Trim to max duration, keeping middle
            excess = duration - self.config.max_clip_duration
            start_trim = excess / 2
            end_trim = excess / 2
            start_time = scene.start_time + start_trim
            end_time = scene.end_time - end_trim
        else:
            start_time = scene.start_time
            end_time = scene.end_time

        return Clip(
            scene=scene,
            start_time=start_time,
            end_time=end_time,
            duration=end_time - start_time,
            score=score,
            is_suitable=duration >= self.config.min_clip_duration,
            notes=f"Selected from scene [{scene.start_time:.2f}s - {scene.end_time:.2f}s]"
        )

    def select_contiguous_clips(self, scenes: List[Scene],
                                 count: int,
                                 style: EditStyle = EditStyle.DEFAULT) -> List[Clip]:
        """Select clips that are contiguous (good for music-synchronized edits).

        Args:
            scenes: List of detected scenes.
            count: Number of clips to select.
            style: Target edit style.

        Returns:
            List of contiguous clips.
        """
        if len(scenes) < count:
            count = len(scenes)

        # Find the best sequence of contiguous clips
        best_sequence = []
        best_score = 0.0

        for start_idx in range(len(scenes) - count + 1):
            sequence = scenes[start_idx:start_idx + count]
            total_score = sum(self._score_scene(s, style) for s in sequence)

            if total_score > best_score:
                best_score = total_score
                best_sequence = sequence

        clips = []
        for scene in best_sequence:
            clip = self._create_clip_from_scene(scene, self._score_scene(scene, style))
            if clip:
                clips.append(clip)

        return clips

    def select_by_timeline_position(self, scenes: List[Scene],
                                     positions: List[float],
                                     style: EditStyle = EditStyle.DEFAULT) -> List[Clip]:
        """Select clips at specific timeline positions.

        Useful for music-beat synchronized editing.

        Args:
            scenes: List of detected scenes.
            positions: Timeline positions (0.0 to 1.0) where clips should start.
            style: Target edit style.

        Returns:
            List of clips at specified positions.
        """
        clips = []

        for pos in positions:
            # Find scene that contains this position
            for scene in scenes:
                scene_progress = (scene.start_time / scene.end_time) if scene.end_time > 0 else 0
                if abs(scene_progress - pos) < 0.1:  # Within 10%
                    clip = self._create_clip_from_scene(scene,
                                                         self._score_scene(scene, style))
                    if clip:
                        clips.append(clip)
                    break

        return clips

    def balance_clips(self, clips: List[Clip],
                      target_duration: float) -> List[Clip]:
        """Balance clips to match target duration.

        Either extends by adding buffer or trims the final clip.

        Args:
            clips: List of clips to balance.
            target_duration: Target total duration.

        Returns:
            Balanced list of clips.
        """
        if not clips:
            return []

        total = sum(c.duration for c in clips)

        if total > target_duration:
            # Trim clips proportionally
            ratio = target_duration / total
            for clip in clips:
                clip.duration *= ratio
                # Trim from start
                clip.end_time = clip.start_time + clip.duration
        elif total < target_duration:
            # Extend last clip if possible
            if clips:
                last_clip = clips[-1]
                extension = target_duration - total
                last_clip.duration += extension
                last_clip.end_time += extension

        return clips