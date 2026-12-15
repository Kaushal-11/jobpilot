from fastapi import APIRouter, HTTPException, status
from sqlmodel import col, select

from app.api.deps import JobDep, SessionDep
from app.models import Answer, AnswerCreate, AnswerRead, AnswerUpdate
from app.models._common import utcnow

router = APIRouter(tags=["answers"])


@router.get("/jobs/{job_id}/answers")
def list_answers(job: JobDep, session: SessionDep) -> list[AnswerRead]:
    answers = session.exec(
        select(Answer).where(Answer.job_id == job.id).order_by(col(Answer.id))
    ).all()
    return [AnswerRead.model_validate(a) for a in answers]


@router.post("/jobs/{job_id}/answers", status_code=status.HTTP_201_CREATED)
def add_question(job: JobDep, data: AnswerCreate, session: SessionDep) -> AnswerRead:
    assert job.id is not None
    answer = Answer(job_id=job.id, question=data.question, why=data.why, skill=data.skill)
    session.add(answer)
    session.commit()
    session.refresh(answer)
    return AnswerRead.model_validate(answer)


@router.patch("/answers/{answer_id}")
def answer_question(answer_id: int, data: AnswerUpdate, session: SessionDep) -> AnswerRead:
    answer = session.get(Answer, answer_id)
    if answer is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, f"Answer {answer_id} not found.")
    answer.answer = data.answer
    answer.answered_at = utcnow()
    session.add(answer)
    session.commit()
    session.refresh(answer)
    return AnswerRead.model_validate(answer)
