from __future__ import annotations

from sqlalchemy import delete, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from api.features.certificate.certificate import Certificate
from api.features.event.event import Event
from api.features.subscription.subscription import EventSubscription


class EventRepository:
    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    async def create(self, event: Event) -> Event:
        self.session.add(event)
        await self.session.commit()
        await self.session.refresh(event)
        return event

    async def list_all(self) -> list[Event]:
        result = await self.session.scalars(select(Event).order_by(Event.id))
        return list(result)

    async def get_by_id(self, event_id: int) -> Event | None:
        return await self.session.get(Event, event_id)

    async def get_by_id_for_update(self, event_id: int) -> Event | None:
        # Trava a linha do evento ate o commit, para duas inscricoes
        # simultaneas nao passarem do limite. O SQLite ignora o FOR UPDATE.
        return await self.session.get(Event, event_id, with_for_update=True)

    async def get_by_user_id(self, user_id: int) -> list[Event]:
        statement = select(Event).where(Event.user_id == user_id).order_by(Event.id)
        result = await self.session.scalars(statement)
        return list(result)

    async def update(self, event: Event) -> Event:
        self.session.add(event)
        await self.session.commit()
        await self.session.refresh(event)
        return event

    async def delete_with_dependents(self, event: Event) -> None:
        """Apaga o evento junto com os certificados e as inscricoes dele.

        As chaves estrangeiras nao tem exclusao em cascata, entao o banco
        recusa apagar um evento que ainda tem inscricoes ou certificados. A
        ordem segue quem aponta para quem: certificado aponta para inscricao e
        evento, inscricao aponta para evento.

        Tudo vai num commit so. Se qualquer passo falhar, o rollback desfaz os
        anteriores e nada fica pela metade.
        """
        subscription_ids = select(EventSubscription.id).where(
            EventSubscription.event_id == event.id
        )
        try:
            # Pelo evento e pela inscricao: um certificado nunca deveria
            # apontar para uma inscricao de outro evento, mas se apontar, ele
            # tambem impediria apagar a inscricao.
            await self.session.execute(
                delete(Certificate).where(
                    or_(
                        Certificate.event_id == event.id,
                        Certificate.subscription_id.in_(subscription_ids),
                    )
                )
            )
            await self.session.execute(
                delete(EventSubscription).where(EventSubscription.event_id == event.id)
            )
            await self._delete_event_row(event)
            await self.session.commit()
        except Exception:
            await self.session.rollback()
            raise

    async def _delete_event_row(self, event: Event) -> None:
        await self.session.delete(event)
        # O flush manda o DELETE agora, ainda dentro da transacao: um erro do
        # banco aparece aqui e cai no rollback acima.
        await self.session.flush()
