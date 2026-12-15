from fastapi import APIRouter, HTTPException, Response, status
from sqlmodel import col, select

from app.api.deps import JobDep, SessionDep
from app.models import Contact, ContactCreate, ContactRead

router = APIRouter(tags=["contacts"])


@router.get("/jobs/{job_id}/contacts")
def list_contacts(job: JobDep, session: SessionDep) -> list[ContactRead]:
    contacts = session.exec(
        select(Contact).where(Contact.job_id == job.id).order_by(col(Contact.id))
    ).all()
    return [ContactRead.model_validate(c) for c in contacts]


@router.post("/jobs/{job_id}/contacts", status_code=status.HTTP_201_CREATED)
def add_contact(job: JobDep, data: ContactCreate, session: SessionDep) -> ContactRead:
    assert job.id is not None
    contact = Contact.model_validate(data, update={"job_id": job.id})
    session.add(contact)
    session.commit()
    session.refresh(contact)
    return ContactRead.model_validate(contact)


@router.delete("/contacts/{contact_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_contact(contact_id: int, session: SessionDep) -> Response:
    contact = session.get(Contact, contact_id)
    if contact is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, f"Contact {contact_id} not found.")
    session.delete(contact)
    session.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)
