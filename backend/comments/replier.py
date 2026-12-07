"""Comment reply generation using ig-reply skill rules.

This module provides the CommentReplier class that generates
human-like replies following the ig-reply skill classification.

Phase 5 enhancements:
- Brand tone configuration per account
- Account-specific reply settings
- Negative sentiment escalation (never auto-reply to negative)
- Toxicity moderation (never reply to toxic comments)
"""

from datetime import datetime
from typing import Optional, Dict, List, Any
import logging
import re
import random
from dataclasses import dataclass, field

from .models import (
    Comment, CommentClassification, CommentBucket,
    ReplyDraft, ApprovalRequest, ApprovalStatus,
    SentimentType, ToxicityLevel, SpamType, TopicType, ReplyStrategy
)
from .config import CommentConfig, BucketPreferences

logger = logging.getLogger(__name__)


@dataclass
class BrandToneConfig:
    """Brand voice configuration for reply generation."""
    name: str = "default"
    default_tone: str = "helpful"  # helpful, friendly, professional, witty, empathetic
    emoji_usage: str = "moderate"  # none, minimal, moderate, heavy
    emoji_set: List[str] = field(default_factory=lambda: ["❤️", "✨", "👍", "🙏", "🔥", "😊", "🎉", "💡"])
    signature: str = ""
    forbidden_words: List[str] = field(default_factory=list)
    preferred_phrases: Dict[str, List[str]] = field(default_factory=dict)
    length_preference: str = "medium"  # short, medium, long
    max_emojis_per_reply: int = 2


@dataclass
class AccountReplyConfig:
    """Per-account reply configuration."""
    account_id: str
    brand_tone: BrandToneConfig = field(default_factory=BrandToneConfig)
    auto_reply_enabled: bool = True
    buckets_to_reply: List[CommentBucket] = field(default_factory=lambda: [
        CommentBucket.KEYWORD, CommentBucket.LEAD, CommentBucket.SUBSTANCE,
        CommentBucket.QUESTION, CommentBucket.SUPPORT
    ])
    # Never auto-reply to these (require human)
    buckets_require_human: List[CommentBucket] = field(default_factory=lambda: [
        CommentBucket.NOISE
    ])
    max_daily_replies: int = 50
    cooldown_minutes: int = 5  # Between replies to same user
    negative_escalation: bool = True  # Escalate negative sentiment to human
    toxicity_block: bool = True  # Block replies to toxic comments
    spam_deflection_only: bool = True  # Only deflect spam, never engage
    approval_required_confidence: float = 0.5  # Below this = approval needed
    auto_approve_keyword: bool = True


class CommentReplier:
    """Generates human-like replies to comments using bucket rules.

    This class implements the ig-reply skill's response patterns
    adjusted for Instagram comment interactions.

    Phase 5 features:
    - Brand tone per account
    - Negative sentiment escalation
    - Toxicity moderation
    - Account-specific configuration
    """

    def __init__(self, config: Optional[CommentConfig] = None):
        """Initialize the comment replier.

        Args:
            config: Configuration for reply generation
        """
        self.config = config or CommentConfig()

        # Response templates per bucket
        self._templates = self._load_templates()

        # Response counter for tracking
        self._response_count = 0

        # Per-account configurations
        self._account_configs: Dict[str, AccountReplyConfig] = {}

        # Initialize default account config
        self._init_default_account_config()

    def _init_default_account_config(self) -> None:
        """Initialize default account configuration."""
        default_tone = BrandToneConfig(
            name="default",
            default_tone=self.config.replies.default_tone,
            emoji_usage="moderate",
            signature="",
            length_preference="medium",
        )
        self._account_configs["default"] = AccountReplyConfig(
            account_id="default",
            brand_tone=default_tone,
            auto_reply_enabled=True,
            approval_required_confidence=self.config.approval.require_approval_threshold,
            auto_approve_keyword=self.config.approval.auto_approve_keyword,
        )

    def set_account_config(self, account_id: str, config: AccountReplyConfig) -> None:
        """Set reply configuration for a specific account."""
        self._account_configs[account_id] = config

    def get_account_config(self, account_id: str) -> AccountReplyConfig:
        """Get reply configuration for an account."""
        return self._account_configs.get(account_id, self._account_configs["default"])

    def set_brand_tone(self, account_id: str, tone_config: BrandToneConfig) -> None:
        """Set brand tone for an account."""
        if account_id not in self._account_configs:
            self._account_configs[account_id] = AccountReplyConfig(account_id=account_id)
        self._account_configs[account_id].brand_tone = tone_config

    def generate_reply(
        self,
        comment: Comment,
        classification: Optional[CommentClassification] = None,
        account_id: str = "default"
    ) -> Optional[ReplyDraft]:
        """Generate a reply draft for a comment.

        Args:
            comment: Comment to reply to
            classification: Optional pre-computed classification
            account_id: Instagram account ID (for per-account config)

        Returns:
            ReplyDraft with the generated response, or None if blocked
        """
        if classification is None:
            classification = self._classify_on_demand(comment)

        bucket = classification.bucket
        account_config = self.get_account_config(account_id)

        # CHECK: Toxicity block - never reply to toxic comments
        if account_config.toxicity_block and classification.toxicity in (
            ToxicityLevel.HIGH, ToxicityLevel.CRITICAL
        ):
            logger.info(
                "Blocked reply: toxicity level %s",
                classification.toxicity.value,
                extra={"comment_id": comment.id, "account_id": account_id}
            )
            return None

        # CHECK: Medium toxicity - escalate to human
        if account_config.toxicity_block and classification.toxicity == ToxicityLevel.MEDIUM:
            logger.info(
                "Escalated reply: medium toxicity",
                extra={"comment_id": comment.id, "account_id": account_id}
            )
            # Still generate but mark as requiring approval
            pass  # Will be handled in approval logic

        # CHECK: Negative sentiment escalation
        if account_config.negative_escalation and classification.sentiment == SentimentType.NEGATIVE:
            logger.info(
                "Escalated reply: negative sentiment",
                extra={"comment_id": comment.id, "account_id": account_id}
            )
            # Still generate but mark as requiring approval
            pass

        # CHECK: Bucket not in auto-reply list
        if bucket not in account_config.buckets_to_reply:
            logger.info(
                "Skipped reply: bucket %s not in auto-reply list",
                bucket.value,
                extra={"comment_id": comment.id, "account_id": account_id}
            )
            return None

        # CHECK: Bucket requires human (NOISE, etc.)
        if bucket in account_config.buckets_require_human:
            if account_config.spam_deflection_only and bucket == CommentBucket.NOISE:
                # Generate deflection reply but require approval
                pass
            else:
                logger.info(
                    "Skipped reply: bucket %s requires human",
                    bucket.value,
                    extra={"comment_id": comment.id, "account_id": account_id}
                )
                return None

        # Generate reply based on bucket type and reply strategy
        reply_text = self._generate_reply_by_strategy(
            comment, classification, account_config
        )

        if not reply_text:
            return None

        # Apply brand tone customization
        reply_text = self._apply_brand_tone(reply_text, account_config.brand_tone)

        # Validate reply length
        reply_text = self._validate_reply_length(reply_text, account_config.brand_tone)

        # Determine if approval needed
        requires_approval = self._should_require_approval(
            bucket, classification, account_config
        )

        return ReplyDraft(
            comment_id=comment.id or "",
            reply_text=reply_text,
            bucket=bucket,
            tone=account_config.brand_tone.default_tone,
            length_category=self._get_length_category(reply_text),
            requires_approval=requires_approval,
            ai_confidence=classification.confidence
        )

    def _generate_reply_by_strategy(
        self,
        comment: Comment,
        classification: CommentClassification,
        account_config: AccountReplyConfig
    ) -> str:
        """Generate reply using the determined reply strategy."""
        strategy = classification.reply_strategy
        bucket = classification.bucket

        if strategy == ReplyStrategy.DIRECT_ANSWER:
            return self._reply_question(comment, classification)
        elif strategy == ReplyStrategy.ACKNOWLEDGE:
            return self._reply_acknowledge(comment, classification, account_config)
        elif strategy == ReplyStrategy.THANK_ONLY:
            return self._reply_support(comment, classification)
        elif strategy == ReplyStrategy.ESCALATE_HUMAN:
            return self._reply_escalation_placeholder(comment, classification)
        elif strategy == ReplyStrategy.DEFLECT:
            return self._reply_deflection(comment, classification)
        elif strategy == ReplyStrategy.DO_NOT_REPLY:
            return ""

        # Fallback to bucket-based
        return self._generate_reply_by_bucket(comment, classification, account_config)

    def _generate_reply_by_bucket(
        self,
        comment: Comment,
        classification: CommentClassification,
        account_config: AccountReplyConfig
    ) -> str:
        """Fallback: generate reply by bucket type."""
        bucket = classification.bucket

        if bucket == CommentBucket.KEYWORD:
            return self._reply_keyword(comment, classification)
        elif bucket == CommentBucket.LEAD:
            return self._reply_lead(comment, classification)
        elif bucket == CommentBucket.SUBSTANCE:
            return self._reply_substance(comment, classification)
        elif bucket == CommentBucket.QUESTION:
            return self._reply_question(comment, classification)
        elif bucket == CommentBucket.SUPPORT:
            return self._reply_support(comment, classification)
        elif bucket == CommentBucket.NOISE:
            return self._reply_noise(comment, classification)
        else:
            return self._fallback_reply(comment, classification)

    def _classify_on_demand(self, comment: Comment) -> CommentClassification:
        """Classify a comment if not already classified."""
        from .classifier import CommentClassifier

        classifier = CommentClassifier(self.config)
        return classifier.classify(comment)

    def _load_templates(self) -> Dict[CommentBucket, List[str]]:
        """Load response templates for each bucket."""
        return {
            CommentBucket.KEYWORD: [
                "Thanks for using the keyword \"{keyword}\"!",
                "Appreciate you saying \"{keyword}\" - here's what I can help with...",
                "Got '{keyword}'? Let me show you what I mean.",
                "You said '{keyword}' - check this out: {tip}",
            ],
            CommentBucket.LEAD: [
                "Hey {username}, I've helped others with {problem}. Try this:",
                "That's exactly the kind of issue I solve. Here's what works:",
                "I understand {problem}. Many people struggle with this.",
                "{username}, this is my sweet spot - here's the solution:",
            ],
            CommentBucket.SUBSTANCE: [
                "Great point, {username}! That adds another layer.",
                "Thanks for sharing that perspective.",
                "Interesting take - here's why that works:",
                "{username}, that's a valid point. In my experience:",
            ],
            CommentBucket.QUESTION: [
                "Great question, {username}!",
                "{username}, here's the answer to your question:",
                "You asked: '{question}' - here's how it works:",
                "Love when people ask questions! Here's the breakdown:",
            ],
            CommentBucket.SUPPORT: [
                "Thanks, {username}! ❤️",
                "Appreciate the love, {username}!",
                "Thanks for the support!",
                "Your support means a lot, {username}!",
            ],
            CommentBucket.NOISE: [
                "Thanks for your comment, {username}.",
                "I keep my comment section clean for genuine questions.",
                "I don't engage with promotional messages.",
                "Your comment has been noted.",
            ],
        }

    def _reply_keyword(self, comment: Comment, classification: CommentClassification) -> str:
        """Generate reply for keyword bucket."""
        keywords = ["tutorial", "easy", "quick", "fast", "step", "how", "works", "pro", "expert"]
        matched_keyword = self._find_keyword(comment.text)

        templates = self._templates[CommentBucket.KEYWORD]
        template = self._pick_template(templates)

        return template.format(
            keyword=matched_keyword or "that",
            username=comment.author_username,
            tip="Here's the key insight: focus on the outcome, not the steps"
        )

    def _reply_lead(self, comment: Comment, classification: CommentClassification) -> str:
        """Generate reply for lead bucket."""
        text_lower = comment.text.lower()

        # Identify the problem type
        if "issue" in text_lower or "problem" in text_lower:
            problem = "that exact problem"
        elif "work" in text_lower:
            problem = "getting it to work"
        elif "help" in text_lower:
            problem = "your question"
        else:
            problem = "the challenge you mentioned"

        templates = self._templates[CommentBucket.LEAD]
        template = self._pick_template(templates)

        return template.format(
            username=comment.author_username,
            problem=problem
        )

    def _reply_substance(self, comment: Comment, classification: CommentClassification) -> str:
        """Generate reply for substance bucket."""
        username = comment.author_username

        templates = self._templates[CommentBucket.SUBSTANCE]
        template = self._pick_template(templates)

        return template.format(username=username)

    def _reply_question(self, comment: Comment, classification: CommentClassification) -> str:
        """Generate reply for question bucket."""
        username = comment.author_username
        question_text = comment.text.strip()

        # Find the core question
        question_match = re.match(r"['\"]?([^'\"]*['\"]?)(\?|$)", question_text)
        question = question_match.group(1) if question_match else "your question"

        templates = self._templates[CommentBucket.QUESTION]
        template = self._pick_template(templates)

        return template.format(
            username=username,
            question=question[:50]
        )

    def _reply_support(self, comment: Comment, classification: CommentClassification) -> str:
        """Generate reply for support bucket."""
        username = comment.author_username

        templates = self._templates[CommentBucket.SUPPORT]
        template = self._pick_template(templates)

        return template.format(username=username)

    def _reply_noise(self, comment: Comment, classification: CommentClassification) -> str:
        """Generate reply for noise/spam bucket."""
        username = comment.author_username

        templates = self._templates[CommentBucket.NOISE]
        template = self._pick_template(templates)

        return template.format(username=username)

    def _reply_acknowledge(
        self,
        comment: Comment,
        classification: CommentClassification,
        account_config: AccountReplyConfig
    ) -> str:
        """Generate acknowledgment reply for LEAD/SUBSTANCE with brand tone."""
        templates = {
            "helpful": [
                "Thanks for sharing, {username}! That's a great point.",
                "Appreciate the insight, {username}. Here's my take:",
                "{username}, great perspective - here's how I see it:",
            ],
            "friendly": [
                "Love this, {username}! 😊 Thanks for adding to the conversation.",
                "That's awesome you mentioned that, {username}!",
                "Great input, {username}! Here's what I think...",
            ],
            "professional": [
                "Thank you for your comment, {username}. Your perspective is noted.",
                "Appreciate the feedback, {username}. Here's our perspective:",
                "{username}, thank you for the thoughtful input.",
            ],
            "empathetic": [
                "I hear you, {username}. That's a really valid point.",
                "Thank you for sharing that, {username}. It matters.",
                "{username}, I appreciate you taking the time to write this.",
            ],
            "witty": [
                "Nailed it, {username}! 👌 Here's the thing though...",
                "Someone gets it! {username} with the facts.",
                "This is the energy we need, {username}. 💯",
            ],
        }

        tone = account_config.brand_tone.default_tone
        tone_templates = templates.get(tone, templates["helpful"])
        template = self._pick_template(tone_templates)

        return template.format(username=comment.author_username)

    def _reply_escalation_placeholder(
        self,
        comment: Comment,
        classification: CommentClassification
    ) -> str:
        """Generate placeholder for escalation - human will customize."""
        return (
            f"[ESCALATED FOR HUMAN REVIEW] "
            f"Thanks for your comment, {comment.author_username}. "
            f"Our team will review this and respond personally."
        )

    def _reply_deflection(self, comment: Comment, classification: CommentClassification) -> str:
        """Generate polite deflection for spam/solicitation."""
        deflection_templates = [
            "Thanks for your comment, {username}. I keep this space focused on genuine discussion.",
            "Appreciate you stopping by, {username}. This isn't the place for that, but thanks anyway.",
            "Hey {username}, thanks for commenting. I don't engage with promotional content here.",
            "Thanks, {username}. For questions about my content, feel free to ask!",
        ]
        template = self._pick_template(deflection_templates)
        return template.format(username=comment.author_username)

    def _fallback_reply(self, comment: Comment, classification: CommentClassification) -> str:
        """Generate fallback reply for unknown buckets."""
        template = "Thanks for your comment, {username}!"
        return template.format(username=comment.author_username)

    def _find_keyword(self, text: str) -> Optional[str]:
        """Find the keyword in comment text."""
        keywords = ["tutorial", "easy", "quick", "fast", "step", "how", "works", "pro", "expert"]
        text_lower = text.lower()

        for kw in keywords:
            if kw in text_lower:
                return kw
        return None

    def _pick_template(self, templates: List[str]) -> str:
        """Pick a template based on response count to avoid repetition."""
        return templates[self._response_count % len(templates)]

    def _apply_brand_tone(self, reply_text: str, brand_tone: BrandToneConfig) -> str:
        """Apply brand tone customization to reply."""
        # Add emojis based on usage level
        if brand_tone.emoji_usage != "none" and brand_tone.emoji_set:
            emoji_count = {
                "minimal": 1,
                "moderate": random.randint(1, min(2, brand_tone.max_emojis_per_reply)),
                "heavy": random.randint(2, brand_tone.max_emojis_per_reply),
            }.get(brand_tone.emoji_usage, 1)

            for _ in range(emoji_count):
                emoji = random.choice(brand_tone.emoji_set)
                # Insert emoji at start or end randomly
                if random.random() > 0.5:
                    reply_text = f"{emoji} {reply_text}"
                else:
                    reply_text = f"{reply_text} {emoji}"

        # Add signature if configured
        if brand_tone.signature:
            reply_text = f"{reply_text}\n\n{brand_tone.signature}"

        # Apply preferred phrases (simple keyword replacement)
        for original, alternatives in brand_tone.preferred_phrases.items():
            if original in reply_text and alternatives:
                replacement = random.choice(alternatives)
                reply_text = reply_text.replace(original, replacement)

        return reply_text

    def _validate_reply_length(self, reply: str, brand_tone: BrandToneConfig) -> str:
        """Validate and adjust reply length."""
        max_length = self.config.replies.max_reply_length
        min_length = self.config.replies.min_reply_length

        # Adjust based on length preference
        if brand_tone.length_preference == "short":
            max_length = min(max_length, 60)
        elif brand_tone.length_preference == "long":
            min_length = max(min_length, 100)

        if len(reply) > max_length:
            # Truncate intelligently
            reply = reply[:max_length - 3].rstrip() + "..."

        if len(reply) < min_length:
            # Add a polite closer
            reply = reply.rstrip() + " Thank you!"

        return reply.strip()

    def _get_length_category(self, reply: str) -> str:
        """Classify reply by length."""
        char_count = len(reply)
        if char_count <= 30:
            return "short"
        elif char_count <= 80:
            return "medium"
        else:
            return "long"

    def _should_require_approval(
        self,
        bucket: CommentBucket,
        classification: CommentClassification,
        account_config: AccountReplyConfig
    ) -> bool:
        """Determine if reply requires approval based on multiple factors."""
        confidence = classification.confidence

        # High confidence + auto-approve conditions
        if confidence >= account_config.approval_required_confidence:
            # Keyword bucket auto-approve if enabled
            if bucket == CommentBucket.KEYWORD and account_config.auto_approve_keyword:
                return False
            # Support bucket with high confidence
            if bucket == CommentBucket.SUPPORT and confidence > 0.7:
                return False

        # Always require approval for:
        # - Negative sentiment (escalation)
        if classification.sentiment == SentimentType.NEGATIVE:
            return True
        # - Medium+ toxicity
        if classification.toxicity in (ToxicityLevel.MEDIUM, ToxicityLevel.HIGH, ToxicityLevel.CRITICAL):
            return True
        # - Scam spam
        if classification.spam_type == SpamType.SCAM:
            return True
        # - Low confidence
        if confidence < 0.5:
            return True

        return True  # Default to approval required

    def generate_batch(
        self,
        comments: List[Comment],
        limit: int = 10,
        account_id: str = "default"
    ) -> List[ReplyDraft]:
        """Generate replies for a batch of comments.

        Args:
            comments: List of comments to generate replies for
            limit: Maximum number of replies to generate
            account_id: Instagram account ID

        Returns:
            List of ReplyDraft objects (None entries filtered out)
        """
        replies = []

        for comment in comments[:limit]:
            if comment.status.value in ["sent", "skipped"]:
                continue

            try:
                reply = self.generate_reply(comment, account_id=account_id)
                if reply:
                    replies.append(reply)
                    self._response_count += 1
            except Exception as e:
                logger.error(f"Error generating reply for comment {comment.id}: {e}")

        return replies

    def customize_reply(
        self,
        draft: ReplyDraft,
        customizations: Dict[str, Any]
    ) -> ReplyDraft:
        """Customize a reply draft with human modifications.

        Args:
            draft: ReplyDraft to customize
            customizations: Dictionary of customizations:
                - add_personal_note: str (add at end)
                - change_tone: str (tone name)
                - make_longer: bool
                - add_emoji: bool
                - review_notes: str (for approval)

        Returns:
            Modified ReplyDraft
        """
        reply_text = draft.reply_text

        if 'add_personal_note' in customizations:
            reply_text += f" {customizations['add_personal_note']}"

        if 'add_emoji' in customizations and customizations['add_emoji']:
            emojis = ["❤️", "✨", "👍", "🙏", "🔥"]
            reply_text = f"{random.choice(emojis)} {reply_text}"

        if 'change_tone' in customizations:
            draft.tone = customizations['change_tone']

        return ReplyDraft(
            comment_id=draft.comment_id,
            reply_text=reply_text,
            bucket=draft.bucket,
            tone=draft.tone,
            length_category=draft.length_category,
            requires_approval=draft.requires_approval,
            ai_confidence=draft.ai_confidence,
            reviewed=draft.reviewed,
            reviewed_by=customizations.get('reviewer'),
            review_notes=customizations.get('review_notes', '')
        )

    def create_approval_request(
        self,
        comment: Comment,
        reply_draft: ReplyDraft,
        priority: str = "normal",
        account_id: str = "default"
    ) -> ApprovalRequest:
        """Create an approval request for a reply draft.

        Args:
            comment: Comment being replied to
            reply_draft: Draft reply awaiting approval
            priority: Approval priority (low, normal, high, urgent)
            account_id: Instagram account ID

        Returns:
            ApprovalRequest for human review
        """
        return ApprovalRequest(
            comment_id=comment.id or "",
            media_id=comment.media_id,
            comment_text=comment.text,
            author_username=comment.author_username,
            account_id=account_id,
            reply_draft=reply_draft.reply_text,
            bucket=reply_draft.bucket.value,
            ai_confidence=reply_draft.ai_confidence,
            priority=priority
        )

    def approve_reply(self, approval_request: ApprovalRequest, approver: str) -> ReplyDraft:
        """Approve a reply from an approval request.

        Args:
            approval_request: The approval request
            approver: Name of the approver

        Returns:
            Ready-to-send ReplyDraft
        """
        approval_request.status = ApprovalStatus.APPROVED
        approval_request.approved_by = approver
        approval_request.approved_at = datetime.now()

        return ReplyDraft(
            comment_id=approval_request.comment_id,
            reply_text=approval_request.reply_draft,
            bucket=CommentBucket(approval_request.bucket),
            tone="helpful",
            requires_approval=False,
            ai_confidence=approval_request.ai_confidence,
            reviewed=True,
            reviewed_by=approver,
            reviewed_at=approval_request.approved_at
        )

    def reject_reply(self, approval_request: ApprovalRequest, reason: str, approver: str) -> None:
        """Reject a reply from an approval request.

        Args:
            approval_request: The approval request
            reason: Rejection reason
            approver: Name of the approver
        """
        approval_request.status = ApprovalStatus.REJECTED
        approval_request.rejected_by = approver
        approval_request.rejected_at = datetime.now()
        approval_request.rejection_reason = reason

        logger.info(f"Reply rejected by {approver}: {reason}")

    def get_stats(self) -> Dict[str, Any]:
        """Get reply generation statistics."""
        return {
            "total_replies_generated": self._response_count,
            "account_configs": len(self._account_configs),
            "config": {
                "max_reply_length": self.config.replies.max_reply_length,
                "default_tone": self.config.replies.default_tone,
                "require_approval_threshold": self.config.approval.require_approval_threshold,
            }
        }