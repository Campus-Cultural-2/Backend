from __future__ import annotations

from sqlalchemy import delete, func, or_, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from api.features.certificate.certificate import Certificate
from api.features.event.event import Event
from api.features.subscription.subscription import EventSubscription
from api.features.user.user import User, UserRole
from api.shared.exceptions import ConflictError, ErrorCode


class UserRepository:
    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    async def create(self, user: User) -> User:
        self.session.add(user)
        email = user.email
        ra = user.ra
        try:
            await self.session.commit()
        except IntegrityError as exc:
            await self.session.rollback()
            raise self._conflict_error(email=email, ra=ra, exc=exc) from exc
        await self.session.refresh(user)
        return user

    async def list_all(
        self, *, role: UserRole | None = None, is_active: bool | None = None
    ) -> list[User]:
        statement = select(User).order_by(User.id)
        if role is not None:
            statement = statement.where(User.role == role)
        if is_active is not None:
            statement = statement.where(User.is_active == is_active)
        result = await self.session.scalars(statement)
        return list(result)

    async def get_by_id(self, user_id: int) -> User | None:
        return await self.session.get(User, user_id)

    async def get_by_id_for_update(self, user_id: int) -> User | None:
        # Trava a linha do usuario ate o commit. No Postgres, quem tentar
        # criar um evento ou uma inscricao para ele no meio da exclusao espera
        # a exclusao terminar. O SQLite ignora o FOR UPDATE.
        return await self.session.get(User, user_id, with_for_update=True)

    async def count_created_events(self, user_id: int) -> int:
        statement = select(func.count()).select_from(Event).where(Event.user_id == user_id)
        return await self.session.scalar(statement) or 0

    async def get_by_ra(self, ra: str) -> User | None:
        statement = select(User).where(User.ra == ra)
        return await self.session.scalar(statement)

    async def get_by_email(self, email: str) -> User | None:
        statement = select(User).where(User.email == email)
        return await self.session.scalar(statement)

    async def get_first_admin(self) -> User | None:
        statement = select(User).where(User.role == UserRole.ADMIN).order_by(User.id)
        return await self.session.scalar(statement)

    async def update(self, user: User) -> User:
        self.session.add(user)
        email = user.email
        ra = user.ra
        try:
            await self.session.commit()
        except IntegrityError as exc:
            await self.session.rollback()
            raise self._conflict_error(email=email, ra=ra, exc=exc) from exc
        await self.session.refresh(user)
        return user

    async def delete_with_dependents(self, user: User) -> None:
        """Apaga o usuario junto com os certificados e as inscricoes dele.

        As chaves estrangeiras nao tem exclusao em cascata, entao o banco
        recusa apagar um usuario que ainda tem inscricoes ou certificados. A
        ordem segue quem aponta para quem: certificado aponta para inscricao e
        usuario, inscricao aponta para usuario.

        Eventos criados pelo usuario nao entram aqui: quem chama precisa
        garantir que ele nao tem nenhum. Se mesmo assim sobrar um evento (por
        exemplo, criado no meio da exclusao), o banco recusa, o rollback
        desfaz tudo e a resposta e um 409, nao um 500.

        Tudo vai num commit so. Se qualquer passo falhar, o rollback desfaz os
        anteriores e nada fica pela metade.
        """
        user_id = user.id
        subscription_ids = select(EventSubscription.id).where(EventSubscription.user_id == user_id)
        try:
            # Pelo usuario e pela inscricao: um certificado nunca deveria
            # apontar para a inscricao de outra pessoa, mas se apontar, ele
            # tambem impediria apagar a inscricao.
            await self.session.execute(
                delete(Certificate).where(
                    or_(
                        Certificate.user_id == user_id,
                        Certificate.subscription_id.in_(subscription_ids),
                    )
                )
            )
            await self.session.execute(
                delete(EventSubscription).where(EventSubscription.user_id == user_id)
            )
            await self._delete_user_row(user)
            await self.session.commit()
        except IntegrityError as exc:
            await self.session.rollback()
            raise user_has_events_error(user_id) from exc
        except Exception:
            await self.session.rollback()
            raise

    async def _delete_user_row(self, user: User) -> None:
        await self.session.delete(user)
        # O flush manda o DELETE agora, ainda dentro da transacao: um erro do
        # banco aparece aqui e cai no rollback acima.
        await self.session.flush()

    @staticmethod
    def _conflict_error(*, email: str, ra: str | None, exc: IntegrityError) -> ConflictError:
        error_text = str(exc.orig)
        if "users.email" in error_text:
            return ConflictError(
                "A user with this email already exists",
                code=ErrorCode.USER_EMAIL_ALREADY_EXISTS,
                details={"field": "email", "value": email},
            )
        return ConflictError(
            "A user with this RA already exists",
            code=ErrorCode.USER_RA_ALREADY_EXISTS,
            details={"field": "ra", "value": ra},
        )


def user_has_events_error(user_id: int, events_count: int | None = None) -> ConflictError:
    """Erro de quem tenta apagar um usuario que ainda e dono de eventos.

    Apagar os eventos junto levaria as inscricoes e os certificados de outros
    alunos. Por isso a API recusa e quem administra decide: apagar os eventos
    antes, ou desativar o usuario em vez de apagar.
    """
    details: dict[str, int] = {"user_id": user_id}
    if events_count is not None:
        details["events_count"] = events_count
    return ConflictError(
        "User has created events. Delete the events first, or deactivate the user instead",
        code=ErrorCode.USER_HAS_EVENTS,
        details=details,
    )
