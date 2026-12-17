"""Internal model output; request identity is bound by code, not copied by an LLM."""
from typing import Literal, Annotated

from pydantic import Field, model_validator

from .contracts import (Coverage,Finding,StrictModel,SalaryMonth,CreditDay,BankAssessment,CityEstimate,BudgetProposal,SalaryReference)

MAX_DRAFT_FINDINGS = 12


class PassageCitation(StrictModel):
    passage_id: str | None = Field(None,min_length=1,max_length=80)
    document_id: str | None = None
    page: int | None = Field(None,ge=1)
    quote: str | None = Field(None,min_length=4,max_length=1200)

    @model_validator(mode='after')
    def valid_reference(self):
        if self.passage_id:
            # The passage ID is the one checked against the file; a second reference beside it is ignored,
            # so one redundant field never costs the whole review.
            self.document_id=self.page=self.quote=None
        elif not (self.document_id and self.page and self.quote):
            raise ValueError('Visual references require document, page and quote')
        return self


class DraftSalaryMonth(SalaryMonth):
    citations: list[PassageCitation] = Field(default_factory=list,max_length=4)


class DraftCreditDay(CreditDay):
    citations: list[PassageCitation] = Field(min_length=1,max_length=8)


class DraftBankAssessment(BankAssessment):
    period_source: PassageCitation
    balance_source: PassageCitation | None = None
    account_source: PassageCitation | None = None
    business_sources: list[PassageCitation] = Field(default_factory=list,max_length=4)
    salary_months: list[DraftSalaryMonth] = Field(default_factory=list,max_length=6)
    large_credit_days: list[DraftCreditDay] = Field(default_factory=list,max_length=8)


class DraftCityEstimate(CityEstimate):
    source: PassageCitation


class DraftBudgetProposal(BudgetProposal):
    cities: list[DraftCityEstimate] = Field(min_length=1,max_length=12)
    dates_sources: list[PassageCitation] = Field(default_factory=list,max_length=4)


class DraftSalaryReference(SalaryReference):
    source: PassageCitation


class DraftFinding(Finding):
    title: str = Field(min_length=3, max_length=100)
    explanation: str = Field(min_length=10, max_length=450)
    suggestion: str = Field(min_length=5, max_length=250)
    citations: list[PassageCitation] = Field(min_length=1, max_length=6)


class DraftReview(StrictModel):
    status: Literal['complete', 'incomplete']
    findings: list[DraftFinding] = Field(max_length=MAX_DRAFT_FINDINGS)
    coverage: list[Coverage] = Field(max_length=300)
    limitations: list[Annotated[str, Field(min_length=1, max_length=180)]] = Field(max_length=6)
    bank_assessments: list[DraftBankAssessment] = Field(default_factory=list,max_length=10)
    budget_proposal: DraftBudgetProposal | None = None
    salary_reference: DraftSalaryReference | None = None

    @model_validator(mode='after')
    def unique_coverage(self):
        keys = [(item.document_id, item.page) for item in self.coverage]
        if len(set(keys)) != len(keys):
            raise ValueError('Duplicate page coverage')
        return self


def gemini_schema():
    """Send Gemini's supported JSON Schema subset; retain strict local validation."""
    from gemini_extraction.schema import to_gemini_schema
    # List/number bounds on nested lists make Google reject the request ("too many states").
    # LIMITS tells the model about them; DraftReview still enforces every one locally.
    def relax(node):
        if isinstance(node,dict):
            return {key:relax(value) for key,value in node.items()
                    if key not in ('minItems','maxItems','minimum','maximum') or isinstance(value,(dict,list))}
        return [relax(item) for item in node] if isinstance(node,list) else node
    return relax(to_gemini_schema(DraftReview))


LIMITS=(f'Output limits: at most {MAX_DRAFT_FINDINGS} findings; title 3-100 characters, explanation 10-450, '
        'suggestion 5-250; 1-6 citations per finding; a visual quote 4-1200 characters; at most 6 limitations of '
        '180 characters; at most 10 bank assessments, each with at most 6 salary months (4 citations each), 8 large '
        'credit days (1-8 citations each) and 4 business sources; a budget proposal has 1-12 cities and at most 4 '
        'date sources. List each document page once in coverage. Each citation uses either passage_id alone or '
        'document_id, page and quote together.')

