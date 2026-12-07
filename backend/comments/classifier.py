"""AI comment classification using bucket rules.

This module provides the CommentClassifier class that implements
the ig-reply skill bucket classification system.
"""

from datetime import datetime
from typing import Optional, Dict, List, Tuple, Any
import logging
import re

from .models import (
    Comment, CommentClassification, CommentBucket,
    ReplyDraft, CommentProcessingResult, CommentStatus,
    SentimentType, ToxicityLevel, SpamType, TopicType, ReplyStrategy
)
from .config import CommentConfig

logger = logging.getLogger(__name__)

# AI provider is injected; imported lazily to keep tests hermetic.
try:  # pragma: no cover - import guard
    from backend.ai_orchestrator.interfaces import AIProvider, MockAIProvider, AIRequest  # type: ignore
    _AI_AVAILABLE = True
except Exception:  # pragma: no cover
    AIProvider = Any  # type: ignore
    MockAIProvider = None  # type: ignore
    AIRequest = None  # type: ignore
    _AI_AVAILABLE = False


def order_index(level: ToxicityLevel) -> int:
    """Severity index of a toxicity level (NONE=0 .. CRITICAL=4)."""
    return list(ToxicityLevel).index(level)


class CommentClassifier:
    """Classifies comments into buckets using AI and rules.

    Buckets follow the ig-reply skill classification:
    - KEYWORD: User commented the requested keyword
    - LEAD: User describing the problem you solve
    - SUBSTANCE: Adds data, disagrees, extends
    - QUESTION: Has a question
    - SUPPORT: Supportive comment (likes, emojis)
    - NOISE: Spam, pitch, bad faith bait
    """

    def __init__(self, config: Optional[CommentConfig] = None, ai_provider: Optional[Any] = None):
        """Initialize the comment classifier.

        Args:
            config: Configuration for classification settings
            ai_provider: Optional AIProvider used as fallback when heuristic
                confidence is below the configured threshold
        """
        self.config = config or CommentConfig()
        self.ai_provider = ai_provider

        # Keyword tracking for keyword comments
        self._track_keywords: List[str] = []

        # Spam detection patterns
        self._spam_patterns = [
            r'\bfollow\s+me\b',
            r'\bdm\s+me\b',
            r'\bbuy\s+now\b',
            r'\bclick\s+here\b',
            r'http[s]?://',
            r'\bpromo\b',
            r'\bdiscount\b',
            r'\bfree\b',
            r'\boffer\b',
            r'\bsale\b',
        ]

        # AI fallback statistics
        self._ai_fallback_calls = 0
        self._ai_fallback_successes = 0

        # Sentiment lexicons (heuristic, deterministic)
        self._positive_words = {
            'love', 'great', 'awesome', 'amazing', 'excellent', 'perfect',
            'beautiful', 'brilliant', 'fantastic', 'wonderful', 'best',
            'thanks', 'thank', 'appreciate', 'helpful', 'useful', 'cool',
            'nice', 'good', 'happy', 'excited', 'impressive', 'insane',
        }
        self._negative_words = {
            'hate', 'terrible', 'awful', 'worst', 'bad', 'broken', 'useless',
            'waste', 'disappointed', 'disappointing', 'frustrating',
            'annoying', 'stupid', 'pathetic', 'garbage', 'trash', 'horrible',
            'scam', 'fake', 'liar', 'lying', 'wrong', 'fails', 'failed',
            'doesn\'t work', 'not working', 'sucks', 'suck',
        }
        # Toxicity markers (mild → severe)
        self._toxic_words = {
            'idiot': ToxicityLevel.HIGH, 'moron': ToxicityLevel.HIGH,
            'stupid': ToxicityLevel.MEDIUM, 'dumb': ToxicityLevel.MEDIUM,
            'loser': ToxicityLevel.HIGH, 'shut up': ToxicityLevel.MEDIUM,
            'kill': ToxicityLevel.CRITICAL, 'die': ToxicityLevel.CRITICAL,
            'hate you': ToxicityLevel.HIGH, 'trash': ToxicityLevel.LOW,
            'garbage': ToxicityLevel.LOW, 'pathetic': ToxicityLevel.HIGH,
            'scam': ToxicityLevel.MEDIUM, 'fraud': ToxicityLevel.MEDIUM,
        }
        # Spam type indicators beyond the generic _spam_patterns
        self._bait_patterns = [
            r'^\s*first\b', r'\b1st\b', r'\bearly squad\b', r'\bnotification\s+squad\b',
            r'\bcommenting\s+for\s+the\s+algorithm\b', r'\balgorithm\b',
        ]
        self._scam_patterns = [
            r'\bfree\s+(?:money|followers|likes|iphone|gift)\b',
            r'\bwhats?app\b.*\b\d{6,}\b',
            r'\bclick\s+(?:this\s+)?link\b',
            r'\bearn\s+\$?\d+\b', r'\bmake\s+\$?\d+\s+(?:per|a)\s+day\b',
            r'\bcrypto\b.*\b(?:profit|double)\b',
        ]
        self._solicitation_patterns = [
            r'\bdm\s+(?:me|us)\b', r'\bcheck\s+(?:my|our)\s+(?:page|profile)\b',
            r'\bcollab\b', r'\bpartnership\b', r'\bpromo\s+code\b',
            r'\bdiscount\s+code\b', r'\bfollow\s+back\b',
        ]

    def classify(self, comment: Comment) -> CommentClassification:
        """Classify a single comment into a bucket.

        Args:
            comment: Comment to classify

        Returns:
            CommentClassification result
        """
        bucket, confidence, reason = self._classify_comment(comment)

        # Multi-dimensional analysis (Phase 5)
        sentiment, sent_conf = self.analyze_sentiment(comment.text)
        toxicity, tox_conf = self.analyze_toxicity(comment.text)
        spam_type, spam_conf = self.analyze_spam_type(comment.text)
        topic, topic_conf = self.analyze_topic(comment.text, bucket)

        # AI fallback when heuristic confidence is low
        ai_used = False
        ai_provider_name = None
        ai_threshold = getattr(self.config, 'ai_fallback_confidence_threshold', 0.55)
        if self.ai_provider is not None and confidence < ai_threshold:
            ai_used, ai_result = self._ai_fallback_classify(comment)
            if ai_used and ai_result:
                ai_provider_name = getattr(self.ai_provider, 'provider_type', 'mock')
                # AI refines dimensions but never overrides bucket triage;
                # confidence is lifted only when AI claims a decisive answer.
                ai_conf = ai_result.get('confidence', 0.0)
                if isinstance(ai_conf, (int, float)) and 0.0 <= float(ai_conf) <= 1.0:
                    confidence = max(confidence, float(ai_conf) * 0.9)
                for key, target in (('sentiment', 'sentiment'), ('toxicity', 'toxicity')):
                    if key in ai_result:
                        value = ai_result[key]
                        try:
                            if key == 'sentiment':
                                sentiment = SentimentType(value)
                                sent_conf = max(sent_conf, 0.6)
                            else:
                                toxicity = ToxicityLevel(value)
                                tox_conf = max(tox_conf, 0.6)
                        except ValueError:
                            pass  # ignore malformed AI dimension output
                self._ai_fallback_successes += 1

        # Reply strategy from dimensions + bucket (deterministic mapping)
        reply_strategy, strategy_reason = self._determine_reply_strategy(
            bucket, sentiment, toxicity, spam_type
        )

        # Update comment with classification
        comment.bucket = bucket
        comment.classification_confidence = confidence
        comment.classification_notes = reason
        comment.status = CommentStatus.CLASSIFIED
        comment.processed_at = datetime.now()

        return CommentClassification(
            comment_id=comment.id or "",
            bucket=bucket,
            confidence=confidence,
            bucket_reason=reason,
            supporting_evidence=self._get_evidence(comment, bucket, reason),
            sentiment=sentiment,
            sentiment_confidence=sent_conf,
            toxicity=toxicity,
            toxicity_confidence=tox_conf,
            spam_type=spam_type,
            spam_confidence=spam_conf,
            topic=topic,
            topic_confidence=topic_conf,
            reply_strategy=reply_strategy,
            strategy_reason=strategy_reason,
            ai_fallback_used=ai_used,
            ai_provider=ai_provider_name,
            should_create_reel=self._should_create_reel(comment, bucket),
            reel_formula="formula_16" if self._should_create_reel(comment, bucket) else None
        )

    # ------------------------------------------------------------------
    # Multi-dimensional analysis (Phase 5)
    # ------------------------------------------------------------------

    def analyze_sentiment(self, text: str) -> Tuple[SentimentType, float]:
        """Heuristic sentiment analysis.

        Returns:
            Tuple of (SentimentType, confidence in [0,1])
        """
        text_lower = text.lower()
        words = re.findall(r"[a-z']+", text_lower)
        pos = sum(1 for w in words if w in self._positive_words)
        neg = sum(1 for w in words if w in self._negative_words)
        # Multi-word negative phrases
        neg += sum(1 for phrase in ("doesn't work", "not working", "hate you")
                   if phrase in text_lower)

        total = pos + neg
        if total == 0:
            return SentimentType.NEUTRAL, 0.4

        if pos > neg and neg == 0:
            return SentimentType.POSITIVE, min(0.95, 0.5 + 0.15 * pos)
        if neg > pos and pos == 0:
            return SentimentType.NEGATIVE, min(0.95, 0.5 + 0.15 * neg)
        if pos > 0 and neg > 0:
            if abs(pos - neg) <= 1:
                return SentimentType.MIXED, 0.6
            if pos > neg:
                return SentimentType.POSITIVE, 0.55
            return SentimentType.NEGATIVE, 0.55
        # One side dominant but other present
        dominant = SentimentType.POSITIVE if pos > neg else SentimentType.NEGATIVE
        return dominant, 0.55

    def analyze_toxicity(self, text: str) -> Tuple[ToxicityLevel, float]:
        """Heuristic toxicity analysis. Toxic comments must never be replied to."""
        text_lower = text.lower()
        worst_level = ToxicityLevel.NONE
        worst_conf = 0.5 if worst_level == ToxicityLevel.NONE else 0.6
        hits = 0

        for marker, level in self._toxic_words.items():
            if marker in text_lower:
                hits += 1
                order = list(ToxicityLevel)
                if order.index(level) > order.index(worst_level):
                    worst_level = level

        # All-caps hostility heuristic
        letters = [c for c in text if c.isalpha()]
        if len(letters) >= 12 and sum(1 for c in letters if c.isupper()) / len(letters) > 0.7:
            if worst_level == ToxicityLevel.NONE:
                worst_level = ToxicityLevel.LOW
            hits += 1

        if worst_level == ToxicityLevel.NONE:
            return ToxicityLevel.NONE, 0.7

        conf = min(0.95, 0.5 + 0.1 * hits + 0.05 * order_index(worst_level))
        return worst_level, conf

    def analyze_spam_type(self, text: str) -> Tuple[SpamType, float]:
        """Categorize spam: NONE / PROMOTIONAL / BAIT / SCAM / DUPLICATE."""
        text_lower = text.lower()

        for pattern in self._scam_patterns:
            if re.search(pattern, text_lower):
                return SpamType.SCAM, 0.9

        if self._is_spam_text(text_lower):
            # Generic spam matched — distinguish promo vs bait
            for pattern in self._bait_patterns:
                if re.search(pattern, text_lower):
                    return SpamType.BAIT, 0.85
            return SpamType.PROMOTIONAL, 0.85

        for pattern in self._bait_patterns:
            if re.search(pattern, text_lower):
                return SpamType.BAIT, 0.7

        return SpamType.NONE, 0.6

    def analyze_topic(self, text: str, bucket: Optional[CommentBucket] = None) -> Tuple[TopicType, float]:
        """Map bucket + text signals to a topic."""
        text_lower = text.lower()

        if bucket == CommentBucket.QUESTION:
            return TopicType.QUESTION, 0.85
        if bucket == CommentBucket.LEAD:
            return TopicType.REQUEST, 0.75
        if bucket == CommentBucket.SUPPORT:
            return TopicType.PRAISE, 0.7
        if bucket == CommentBucket.NOISE:
            for pattern in self._solicitation_patterns:
                if re.search(pattern, text_lower):
                    return TopicType.SOLICITATION, 0.8
            return TopicType.OTHER, 0.6
        if bucket == CommentBucket.KEYWORD:
            return TopicType.REQUEST, 0.8

        # SUBSTANCE and unclassified: use sentiment signals
        if any(w in text_lower for w in self._negative_words):
            return TopicType.COMPLAINT, 0.65
        if any(w in text_lower for w in self._positive_words):
            return TopicType.PRAISE, 0.6
        if '?' in text_lower:
            return TopicType.QUESTION, 0.7
        return TopicType.FEEDBACK, 0.55

    def _determine_reply_strategy(
        self,
        bucket: CommentBucket,
        sentiment: SentimentType,
        toxicity: ToxicityLevel,
        spam_type: SpamType,
    ) -> Tuple[ReplyStrategy, str]:
        """Deterministically map dimensions to a reply strategy.

        Safety order: toxicity > scam > negative escalation > spam deflection.
        """
        order = list(ToxicityLevel)
        if order.index(toxicity) >= order.index(ToxicityLevel.HIGH):
            return ReplyStrategy.DO_NOT_REPLY, f"Toxicity {toxicity.value} — never replied, flagged for moderation"
        if toxicity == ToxicityLevel.MEDIUM:
            return ReplyStrategy.ESCALATE_HUMAN, "Medium toxicity — human review required"

        if spam_type == SpamType.SCAM:
            return ReplyStrategy.DO_NOT_REPLY, "Scam content — never replied"

        if sentiment == SentimentType.NEGATIVE:
            return ReplyStrategy.ESCALATE_HUMAN, "Negative sentiment — escalated to human for careful handling"

        if spam_type in (SpamType.PROMOTIONAL, SpamType.BAIT):
            if bucket == CommentBucket.NOISE:
                return ReplyStrategy.DEFLECT, "Spam/bait — polite deflection only"

        if bucket == CommentBucket.QUESTION:
            return ReplyStrategy.DIRECT_ANSWER, "Question — direct answer drafted"
        if bucket == CommentBucket.SUPPORT:
            return ReplyStrategy.THANK_ONLY, "Support — thank-only reply"
        if bucket == CommentBucket.LEAD:
            return ReplyStrategy.ACKNOWLEDGE, "Lead — acknowledge their problem"
        if bucket == CommentBucket.NOISE:
            return ReplyStrategy.DO_NOT_REPLY, "Noise — no reply"

        return ReplyStrategy.ACKNOWLEDGE, "Substance — acknowledge and extend"

    def _ai_fallback_classify(self, comment: Comment) -> Tuple[bool, Optional[Dict[str, Any]]]:
        """Consult the injected AI provider for a low-confidence comment.

        Returns:
            Tuple of (provider_consulted_successfully, parsed_result_or_None)
        """
        self._ai_fallback_calls += 1
        prompt = (
            "Classify this Instagram comment. Reply as JSON with keys: "
            'sentiment ("positive"|"neutral"|"negative"|"mixed"), '
            'toxicity ("none"|"low"|"medium"|"high"|"critical"), '
            "confidence (0-1). Comment: " + comment.text[:500]
        )
        try:
            request = AIRequest(prompt=prompt, max_tokens=200)
        except Exception:
            # AIRequest unavailable; use a minimal shim via provider.complete kwargs
            try:
                response = self.ai_provider.complete(prompt=prompt, max_tokens=200)  # type: ignore[call-arg]
            except Exception as exc:
                logger.warning("AI fallback provider call failed: %s", exc)
                return False, None
            return self._parse_ai_response(getattr(response, 'content', None) or str(response))
        try:
            response = self.ai_provider.complete(request)
            return self._parse_ai_response(getattr(response, 'content', None) or str(response))
        except Exception as exc:
            logger.warning("AI fallback provider call failed: %s", exc)
            return False, None

    def _parse_ai_response(self, content: Optional[str]) -> Tuple[bool, Optional[Dict[str, Any]]]:
        """Parse AI JSON output into a dimension dict, tolerating noise."""
        if not content:
            return False, None
        try:
            import json as _json
            start = content.find('{')
            end = content.rfind('}')
            if start == -1 or end == -1 or end <= start:
                return False, None
            data = _json.loads(content[start:end + 1])
            if not isinstance(data, dict):
                return False, None
            return True, data
        except Exception:
            return False, None

    def get_ai_fallback_stats(self) -> Dict[str, int]:
        """AI fallback usage statistics."""
        return {
            "ai_fallback_calls": self._ai_fallback_calls,
            "ai_fallback_successes": self._ai_fallback_successes,
        }

    def _classify_comment(self, comment: Comment) -> Tuple[CommentBucket, float, str]:
        """Internal method to classify a comment.

        Returns:
            Tuple of (bucket, confidence, reason)
        """
        text_lower = comment.text.lower()
        support_score = self._calculate_support_score(comment)
        question_score = self._calculate_question_score(comment)
        lead_score = self._calculate_lead_score(comment)
        keyword_match = self._check_keyword_match(comment)

        # Priority order for classification
        if keyword_match:
            return CommentBucket.KEYWORD, 0.95, f"Comment contains tracked keyword: {keyword_match}"

        if question_score > 0.7:
            return CommentBucket.QUESTION, min(0.95, question_score), f"Clear question detected, {comment.like_count} likes"

        if lead_score > 0.6:
            return CommentBucket.LEAD, min(0.9, lead_score), "User describing a problem/need"

        if question_score > 0.4:
            return CommentBucket.QUESTION, question_score, "Possible question, low confidence"

        if support_score > 0.5:
            return CommentBucket.SUPPORT, support_score, f"Supportive comment with {comment.like_count} likes"

        # Check for spam/noise
        if self._is_spam(comment):
            return CommentBucket.NOISE, 0.9, "Spam or promotional content detected"

        # Default to substance if no clear match
        if len(comment.text.strip()) > 20:
            return CommentBucket.SUBSTANCE, 0.5, "Extended comment, likely substance"

        return CommentBucket.SUPPORT, 0.6, "Short comment, defaults to support"

    def _calculate_support_score(self, comment: Comment) -> float:
        """Calculate how supportive a comment is.

        Score based on likes, emojis, short text, positive language.
        """
        score = 0.0

        # Likes boost support score
        if comment.like_count > 0:
            score += min(0.3, comment.like_count * 0.05)

        # Short text often means support
        text_len = len(comment.text.strip())
        if text_len <= 15:
            score += 0.3
        elif text_len <= 30:
            score += 0.1

        # Check for support keywords
        support_patterns = [
            r'^\s*(\\+|🔥|❤️|👍|🎉|🎊|✨|💯)\s*$',  # Just emojis
            r'\bgreat\b', r'\bgood\b', r'\bnice\b', r'\bloody\b', r'\bawesome\b',
            r'\bamazing\b', r'\bbeautiful\b', r'\bperfect\b', r'\bcool\b',
        ]

        text_lower = comment.text.lower()
        for pattern in support_patterns:
            if re.search(pattern, text_lower):
                score += 0.4
                break

        return min(1.0, score)

    def _calculate_question_score(self, comment: Comment) -> float:
        """Calculate probability comment is a question."""
        score = 0.0

        # Direct question marks
        if '?' in comment.text:
            score += 0.4

        # Question words (weighted)
        question_words = ['what', 'how', 'why', 'when', 'where', 'who', 'can i', 'could i']
        text_lower = comment.text.lower()
        for word in question_words:
            if word in text_lower:
                score += 0.15

        # Interrogative patterns
        if re.match(r'^can\s+\w+', text_lower):
            score += 0.2
        if re.match(r'^what\s+is', text_lower):
            score += 0.15
        if re.match(r'^how\s+(?:does|can|to|should|work)', text_lower):
            score += 0.2
            score += 0.15

        # High engagement suggests important question
        if comment.like_count >= 5:
            score += 0.1

        return min(1.0, score)

    def _calculate_lead_score(self, comment: Comment) -> float:
        """Calculate probability comment is from a lead (problem describer)."""
        score = 0.0
        text_lower = comment.text.lower()

        # Problem description keywords
        problem_keywords = [
            'issue', 'problem', 'trouble', 'difficulty', 'tricky',
            'works for you', 'not working', 'doesn\'t work', 'broken',
            'frustrating', 'confused', 'stuck', 'help with',
            'has anyone', 'i am having', 'i keep getting',
        ]

        for keyword in problem_keywords:
            if keyword in text_lower:
                score += 0.2

        # Extended text suggests explanation
        if len(comment.text.strip()) > 50:
            score += 0.15

        # Questions phrased as problem ("I keep getting...")
        if 'i keep' in text_lower or 'i am having' in text_lower:
            score += 0.2

        # Engagement suggests importance
        if comment.like_count >= 3:
            score += 0.1

        return min(1.0, score)

    def _check_keyword_match(self, comment: Comment) -> Optional[str]:
        """Check if comment contains a tracked keyword.

        Returns:
            Matched keyword or None
        """
        text_lower = comment.text.lower()

        for keyword in self._track_keywords:
            if keyword.lower() in text_lower:
                return keyword

        return None

    def _is_spam(self, comment: Comment) -> bool:
        """Check if comment is spam or noise."""
        return self._is_spam_text(comment.text.lower())

    def _is_spam_text(self, text_lower: str) -> bool:
        """Spam check against a pre-lowercased text."""
        # Check configured spam keywords
        for keyword in self.config.spam_keywords:
            if keyword.lower() in text_lower:
                return True

        # Check spam patterns
        for pattern in self._spam_patterns:
            if re.search(pattern, text_lower):
                return True

        return False

    def _should_create_reel(self, comment: Comment, bucket: CommentBucket) -> bool:
        """Determine if this question comment should become a Reel."""
        if bucket != CommentBucket.QUESTION:
            return False

        # Threshold from config
        return comment.like_count >= self.config.buckets.question_reel_threshold

    def _get_evidence(self, comment: Comment, bucket: CommentBucket, reason: str) -> List[str]:
        """Get supporting evidence for bucket classification."""
        evidence = []

        if comment.like_count > 0:
            evidence.append(f"{comment.like_count} likes")

        if len(comment.text) > 50:
            evidence.append("extended text")

        if bucket == CommentBucket.SUPPORT:
            evidence.append("short supportive text")

        if bucket == CommentBucket.NOISE:
            evidence.append("spam pattern detected")

        return evidence

    def set_keywords(self, keywords: List[str]) -> None:
        """Set keywords to track for keyword bucket classification."""
        self._track_keywords = keywords

    def get_keywords(self) -> List[str]:
        """Get currently tracked keywords."""
        return self._track_keywords.copy()

    def classify_batch(
        self,
        comments: List[Comment],
        filter_buckets: Optional[List[CommentBucket]] = None
    ) -> CommentProcessingResult:
        """Classify a batch of comments.

        Args:
            comments: List of comments to classify
            filter_buckets: Only classify comments in these buckets (None = all)

        Returns:
            CommentProcessingResult with counts
        """
        start_time = datetime.now()

        # Accumulate results first to ensure bucket_counts matches total_processed
        bucket_counts: Dict[CommentBucket, int] = {b: 0 for b in CommentBucket}
        reels_recommended: List[str] = []
        replies_drafted: List[ReplyDraft] = []
        processed_count = 0

        for comment in comments:
            if comment.status == CommentStatus.SENT:
                continue

            processed_count += 1
            classification = self.classify(comment)

            # Update counts
            bucket = classification.bucket
            bucket_counts[bucket] += 1

            # Track Reel recommendations
            if classification.should_create_reel:
                reels_recommended.append(classification.comment_id)

        # Create result with validated counts that match total_processed
        result = CommentProcessingResult(
            total_processed=processed_count,
            bucket_counts=bucket_counts,
            reels_recommended=reels_recommended,
            replies_drafted=replies_drafted,
            processing_time_seconds=(datetime.now() - start_time).total_seconds(),
            processed_at=datetime.now(),
        )

        return result

    def get_stats(self) -> Dict[str, int]:
        """Get classification statistics."""
        stats = {
            "tracked_keywords": len(self._track_keywords),
            "spam_patterns": len(self._spam_patterns),
            "toxic_markers": len(self._toxic_words),
        }
        stats.update(self.get_ai_fallback_stats())
        return stats