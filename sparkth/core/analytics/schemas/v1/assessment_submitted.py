"""Analytics event schema: ``assessment.submitted`` (v1).

Records a learner's score on a competency's assessment, and whether they passed. Nothing records it yet.
"""

from sparkth.core.analytics.schemas import AnalyticsEventSchema


class AssessmentSubmitted(AnalyticsEventSchema):
    event_type = "assessment.submitted"
    version = 1

    learner_id: str
    competency_id: str
    score: float
    passed: bool
