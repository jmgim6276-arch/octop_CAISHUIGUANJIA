"""Current user's private clause library and isolated text previews."""

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel, ConfigDict, Field

from octop.infra.contracts.rule_library import Record, RuleCard, RuleLibrary
from octop.infra.contracts.service import ContractService

from .contracts import service

router = APIRouter()


def library(contracts: ContractService = Depends(service)) -> RuleLibrary:
    return RuleLibrary(contracts)


class Preview(BaseModel):
    model_config = ConfigDict(extra="forbid")
    text: str = Field(min_length=1, max_length=50000)
    key: str = Field(default="", max_length=100)
    draft: RuleCard | None = None


@router.get("")
def rules(svc: RuleLibrary = Depends(library)) -> list[Record]:
    return svc.list_rules()


@router.post("/test")
def preview(body: Preview, svc: RuleLibrary = Depends(library)) -> list[Record]:
    return svc.test(body.text, body.key, body.draft)


@router.post("", status_code=201)
def add(card: RuleCard, svc: RuleLibrary = Depends(library)) -> list[Record]:
    return svc.change(card)


@router.put("/{key}")
def update(
    key: str,
    card: RuleCard,
    version: str = Query("", max_length=100),
    svc: RuleLibrary = Depends(library),
) -> list[Record]:
    return svc.change(card, key, version)


@router.delete("/{key}")
def remove(
    key: str,
    version: str = Query("", max_length=100),
    svc: RuleLibrary = Depends(library),
) -> list[Record]:
    return svc.change(None, key, version)
